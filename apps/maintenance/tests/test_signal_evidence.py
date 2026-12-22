from collections.abc import Callable
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import asdict, replace
from threading import get_ident
from unittest import skipUnless
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext

from apps.assets.models import Asset

from .. import activation_consistency as service, asset_plan_signals
from ..asset_plan_simulation import decide_plan_review, plan_review_history, prepare_plan_review, submit_plan_review
from ..asset_plan_triggers import TriggerChange
from ..models import PlanReviewRound, TriggerCounter
from ..signal_report import SignalReport
from ..simulation_snapshot import capture_candidate
from .signal_race_fixtures import SignalRaceFixture, backend_pid
from .test_document_races import independent_commits, transaction_mode
from .test_document_transactions import settings
from .test_signal_races import ALARM, WARNING
from .test_simulation_read_races import interleave


def coordinates(value):
    return value.asset.asset_code, value.draft_number, value.config_number, value.inspection_number


class EvidenceFixture(SignalRaceFixture):
    mode = "standalone"

    def setUp(self):
        super().setUp()
        self.signal_draft()
        self.assets = Asset.objects.filter(pk=self.asset.pk)

    def events(self, kind):
        return [value for event, value in self.trace if event == kind]

    def observe_attempts(self, writes: tuple[Callable[[], None], ...], *,
                         restore: Callable[[], None] | None = None) -> SignalReport:
        """Observe real reads and commit after each pre-read, or once after the first business read."""
        self.trace = []
        reader = get_ident()
        postgres = connection.vendor == "postgresql"
        snapshot = postgres and self.mode == "standalone"
        reader_pid = backend_pid() if postgres else None
        real_point, real_read = service._point, service._read_once

        def commit(write):
            with transaction.atomic():
                self.assertNotEqual(backend_pid(), reader_pid)
                write()
                transaction.on_commit(lambda: self.trace.append(("commit", self.assets.get().asset_code)))

        def point(pk):
            value = real_point(pk)
            if get_ident() == reader:
                self.trace.append(("point", value))
            return value

        def read(pk):
            if get_ident() != reader:
                return real_read(pk)
            index = len(self.events("read"))
            if snapshot:
                self.assertEqual(settings(), (False, "repeatable read", "on"))
            elif postgres:
                # The previous attempt may have short-circuited before its final point.
                self.assertTrue(self.trace)
                self.assertEqual(self.trace[-1][0], "point")
                self.trace.append(("before", self.trace[-1][1]))
                if index < len(writes):
                    run(lambda: commit(writes[index]))
            value = real_read(pk)
            self.trace.append(("read", value))
            if not index and restore:
                run(lambda: commit(restore))
            return value

        real_build = service.build_report

        def build(facts, baseline):
            report = real_build(facts, baseline)
            if get_ident() == reader:
                self.trace.append(("built", (facts, baseline, report)))
            return report

        def snapshot_writes():
            for write in writes:
                commit(write)

        with transaction_mode(self.mode):
            initial = settings()
            if postgres:
                self.assertEqual(initial, (snapshot, "read committed", "off"))
            writer = independent_commits() if not snapshot and (writes or restore) else nullcontext()
            with (writer as run, patch.object(service, "_point", point),
                  patch.object(service, "_read_once", read),
                  patch.object(service, "build_report", build),
                  patch.object(service, "read_ledger", wraps=service.read_ledger) as ledger,
                  patch.object(asset_plan_signals, "prepare_signals",
                               wraps=asset_plan_signals.prepare_signals) as prepare,
                  patch.object(asset_plan_signals, "read_plan_activation_gaps",
                               wraps=asset_plan_signals.read_plan_activation_gaps) as gaps):
                try:
                    if snapshot and writes:
                        result = interleave(self.read_signals, snapshot_writes, '"assets_asset"')
                    else:
                        result = self.read_signals()
                except Exception as error:
                    self.trace.append(("error", error))
                    raise
                else:
                    self.trace.append(("return", result))
                finally:
                    self.calls = prepare.call_count, gaps.call_count, ledger.call_count
                    self.expected_commits = len(writes) + int(restore is not None)
            self.assertEqual(settings(), initial)
        self.check_calls()
        return result

    def check_calls(self):
        preparations, public_reads, ledger_calls = self.calls
        self.assertEqual((preparations, public_reads, ledger_calls), (1, 1, 0))
        self.assertEqual(len(self.events("commit")), self.expected_commits)

    def mutate_candidate(self):
        self.candidate.version = "3"
        self.candidate.rows[0].reset = "自动复位"
        self.candidate.rows.reverse()
        self.assertEqual(self.assets.update(name="新名称"), 1)

    def rename(self, code):
        self.asset.asset_code = code
        self.asset.save(update_fields=["asset_code"])


class StableEvidence(EvidenceFixture, TransactionTestCase):
    def test_persistent_damage(self):
        self.assertEqual(self.version.trigger_batches.get().number, 1)
        self.assertEqual(TriggerCounter._writer.filter(version=self.version).update(number=3), 1)
        result = self.observe_attempts(())
        self.assertEqual(len(self.events("read")), 1)
        self.assertEqual(tuple(r.item.gap.task_id for r in result.items), ("O01", "O02"))
        self.assertEqual((result.rank, result.selection.scope, result.selection.total), (5, "partial", None))
        self.assertEqual(result.counts, (1, 1, 0, 0))
        header = result.gaps.current.header
        self.assertEqual((header.config_number, header.inspection_number), (None, 1))
        self.assertTrue(result.gaps.current.problems)

    def test_reports_stay_detached(self):
        first = self.observe_attempts(())
        self.assertEqual(len(self.events("read")), 1)
        saved = asdict(first)
        second = self.observe_attempts(())
        self.assertEqual(len(self.events("read")), 1)
        self.mutate_candidate()
        fresh = self.read_signals()
        self.assertNotEqual(first.catalog, fresh.catalog)
        self.assertNotEqual(first.gaps, fresh.gaps)
        self.assertEqual(fresh.gaps.current.header.asset.name, "新名称")
        self.assertEqual(fresh.items[0].rank, 2)
        with self.assertNumQueries(0):
            for report in (first, second):
                self.assertEqual(asdict(report), saved)
                self.assertEqual(asdict(deepcopy(report)), saved)


@skipUnless(connection.vendor == "postgresql", "Existing PostgreSQL transaction")
class OuterStableEvidence(StableEvidence):
    mode = "outer"


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrent signal reads")
class SnapshotSignalEvidence(EvidenceFixture, TransactionTestCase):
    def test_observed_aba(self):
        stable = self.read_signals()

        def change():
            self.rename("B")

        def restore():
            self.rename("A")

        if self.mode == "standalone":
            result = self.observe_attempts((change, restore))
            expected = ["A"]
            order = ["commit", "commit", "read"]
        else:
            result = self.observe_attempts((change,), restore=restore)
            expected = ["B", "A"]
            order = ["commit", "read", "commit", "read"]
            self.assertEqual([p.coordinates.draft.asset.asset_code for p in self.events("before")], ["A", "A"])
        self.assertEqual([kind for kind, _ in self.trace if kind in ("commit", "read")], order)
        self.assertEqual(self.events("commit"), ["B", "A"])
        self.assertEqual([f.report.asset.asset_code for f, _ in self.events("read")], expected)
        self.assertEqual(result, stable)
        self.assertEqual(result, self.read_signals())

    def test_irrelevant_ledger_fields(self):
        for field, value in (("model", "Y-2"), ("manufacturer", "乙厂")):
            with self.subTest(field=field):
                original = self.assets.values().get()
                self.assertNotEqual(original[field], value)
                before = self.read_signals()

                def update():
                    self.assertEqual(self.assets.update(**{field: value}), 1)

                with CaptureQueriesContext(connection) as queries:
                    during = self.observe_attempts((update,))
                self.assertEqual(self.assets.values().get(), original | {field: value})
                self.assertEqual(len(self.events("read")), 1)
                self.assertEqual(before, during)
                self.assertEqual(during, self.read_signals())
                asset_sql = [q["sql"] for q in queries if '"assets_asset"' in q["sql"]]
                self.assertTrue(asset_sql)
                for sql in asset_sql:
                    self.assertNotRegex(sql, r'"(model|manufacturer)"')


class OuterSignalEvidence(SnapshotSignalEvidence):
    mode = "outer"

    def check_attempts(self, writes, before, used):
        if len(writes) == 2:
            with self.assertRaises(ValidationError) as caught:
                self.observe_attempts(writes)
            self.check_calls()
            self.assertEqual(caught.exception.code, "activation_gaps_changed")
            self.assertIs(self.events("error")[0], caught.exception)
            self.assertFalse(self.events("return"))
            self.assertFalse(self.events("built"))
        else:
            result = self.observe_attempts(writes)
            self.assertEqual(result, self.read_signals())
            self.assertEqual(len(self.events("read")), 2)
            # Values can coincide after a single commit. Only the retry may supply the report.
            first, retry = self.events("read")
            self.assertIsNot(first[0], retry[0])
            self.assertIsNot(first[1], retry[1])
            self.assertEqual(len(self.events("built")), 1)
            facts, baseline, report = self.events("built")[0]
            self.assertIs(facts, retry[0])
            self.assertIs(baseline, retry[1])
            self.assertIs(result.gaps, report)
        self.assertEqual([coordinates(p.coordinates.draft) for p in self.events("before")], before)
        self.assertEqual([coordinates(f.report) for f, _ in self.events("read")], used)

    def maintenance(self):
        self.maintain(TriggerChange(self.m02, "save", WARNING), number=1)

    def inspection(self):
        self.inspect_save(TriggerChange(self.o01, "save", ALARM), number=1)

    def new_draft(self):
        choice = replace(self.signal_choice, item_ids=self.signal_choice.item_ids[1:])
        self.save(choice, expected_number=2)

    def test_rename_then_maintenance(self):
        self.check_attempts((lambda: self.rename("B"), self.maintenance),
                            [("A", 2, 1, 1), ("B", 2, 1, 1)], [("B", 2, 1, 1), ("B", 2, 2, 1)])
        first, second = [facts for facts, _ in self.events("read")]
        self.assertEqual([dict(f.last[0].values) for f in (first, second)], [ALARM, WARNING])

    def test_rename_recovers(self):
        self.check_attempts((lambda: self.rename("B"),),
                            [("A", 2, 1, 1), ("B", 2, 1, 1)], [("B", 2, 1, 1)] * 2)

    def test_inspection_then_draft(self):
        self.check_attempts((self.inspection, self.new_draft),
                            [("A", 2, 1, 1), ("A", 2, 1, 2)], [("A", 2, 1, 2), ("A", 3, 0, 0)])
        first, second = [facts for facts, _ in self.events("read")]
        self.assertEqual(dict(first.last[1].values), ALARM)
        self.assertNotEqual(first.version_id, second.version_id)
        self.assertFalse(second.last)

    def test_inspection_recovers(self):
        self.check_attempts((self.inspection,),
                            [("A", 2, 1, 1), ("A", 2, 1, 2)], [("A", 2, 1, 2)] * 2)

    def check_simulation(self, action=None):
        pk = self.asset.pk
        expected = prepare_plan_review(pk).expected
        snapshot = capture_candidate(pk).snapshot
        self.assertIsNotNone(snapshot)

        def submit():
            return submit_plan_review(pk, actor=self.actor, expected=expected)

        if action:
            key = submit().key
            note = "补核依据" if action == "returned" else ""

            def write():
                decide_plan_review(pk, key=key, action=action, actor=self.peer, note=note)
        else:
            write = submit
        before = self.read_signals()
        result = self.observe_attempts((write,))
        self.assertEqual(before.items, result.items)
        self.assertNotEqual(before.gaps.simulation, result.gaps.simulation)
        self.assertEqual(result, self.read_signals())
        start, retry = self.events("before")
        self.assertNotEqual(start.coordinates.chain, retry.coordinates.chain)
        self.assertEqual(start.coordinates.draft, retry.coordinates.draft)
        self.assertEqual(start.baseline.snapshot, snapshot if action else None)
        history = plan_review_history(pk)
        summary, = history.entries
        self.assertFalse(history.problems)
        self.assertEqual((summary.state, summary.submitted_by_id), (action or "pending", self.actor.pk))
        self.assertEqual(summary.actor_id, self.peer.pk if action else None)
        self.assertEqual(summary.key.round_id, PlanReviewRound.objects.get(number=1).pk)
        self.assertEqual(retry.baseline.summary, summary)
        self.assertEqual([baseline for _, baseline in self.events("read")], [retry.baseline] * 2)
        sim = result.gaps.simulation
        state = {None: "待审", "checked": "模拟核对完成", "returned": "退回"}[action]
        self.assertEqual((sim.number, sim.draft_number, sim.state, sim.source), (1, 2, state, "已核实"))
        self.assertEqual(sim.snapshot, snapshot)
        self.assertEqual(sim.templates, ((self.key, 1, 1),))
        self.assertEqual((sim.submitted_at, sim.decided_at), (summary.submitted_at, summary.decided_at))
        self.assertIsNotNone(sim.submitted_at)
        if action:
            self.assertEqual(sim.note, note)
            self.assertGreaterEqual(sim.decided_at, sim.submitted_at)
            self.assertIn("已解锁", sim.notice)
        else:
            self.assertIsNone(sim.decided_at)
            self.assertIn("待审锁定", sim.notice)
        comparison = result.gaps.comparison
        self.assertEqual((comparison.extent, comparison.message, comparison.provenance), ("完整", "无业务字段变化", ()))
        self.assertTrue(comparison.business.complete)
        self.assertFalse(comparison.business.changes)

    def test_only_simulation_changed(self):
        self.check_simulation()

    def test_only_checked(self):
        self.check_simulation("checked")

    def test_only_returned(self):
        self.check_simulation("returned")

    def test_one_candidate_across_retry(self):
        before = self.read_signals()
        saved = deepcopy(before.catalog)
        result = self.observe_attempts((), restore=self.mutate_candidate)
        self.assertEqual([kind for kind, _ in self.trace if kind in ("read", "commit")], ["read", "commit", "read"])
        first, second = [f.report.asset.name for f, _ in self.events("read")]
        self.assertEqual((first, second), (before.gaps.current.header.asset.name, "新名称"))
        self.assertNotEqual(first, second)
        self.assertEqual([p.coordinates.draft.asset.name for p in self.events("before")], [first, second])
        self.assertEqual(result.catalog, saved)
        self.assertEqual(result.items, before.items)
        self.assertEqual([r.number for r in result.catalog.prepared.rows], list(range(18, 25)))
        fresh = self.read_signals()
        self.assertEqual(result.gaps, fresh.gaps)
        self.assertNotEqual(fresh.catalog, saved)
        self.assertEqual(fresh.catalog.prepared.header.version, "3")
        self.assertEqual([r.number for r in fresh.catalog.prepared.rows], list(range(24, 17, -1)))
        self.assertEqual(fresh.catalog.prepared.rows[-1].reset, "自动复位")


class ManualSignalEvidence(OuterSignalEvidence):
    mode = "manual"
