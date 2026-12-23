from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from functools import partial
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TransactionTestCase

from apps.assets.models import Asset
from apps.workorders.models import WorkOrder

from .. import activation_consistency as consistency
from .. import asset_plan_simulation as simulation
from ..asset_plan_candidates import JointReport, preflight_plan_candidates as read
from ..calendar_input import _named_zones
from ..models import ExemptionCounter
from ..simulation_preparation import SubmissionVersion
from . import test_asset_plan_selection as selection
from .joint_fixtures import candidates
from .joint_plan_fixtures import JointPlanFixture
from .test_activation_service import ReadOnly
from .test_document_races import transaction_mode
from .test_document_transactions import settings


MODES = ("standalone", "outer", "manual")
ALL = ("calendar", "roster", "documents", "signals")
CASES = ((), ("signals",), ("documents",), ALL)


def inputs(kinds):
    available = candidates()
    return {kind: available[kind] for kind in kinds}


def timestamp():
    # Use a native cursor so the probe never counts as business SQL.
    with connection.connection.cursor() as cursor:
        cursor.execute("SELECT transaction_timestamp()")
        return cursor.fetchone()[0]


class JointTransactions(JointPlanFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.device_a()
        self.asset_row = Asset.objects.filter(pk=self.asset.pk)

    def observe(self, call: Callable[[], JointReport]) -> tuple[JointReport, tuple[str, ...]]:
        before = settings()
        native = connection.connection
        postgres = connection.vendor == "postgresql"
        expected = (False, *before[1:])
        stamps = set()
        if postgres and before[0]:
            expected = (False, "repeatable read", "on")
        elif postgres:
            stamps.add(timestamp())
        statements, boundaries = [], []

        def trace(sql):
            # SQLite COMMIT/ROLLBACK can bypass Django's execute wrapper.
            verb = sql.split(maxsplit=1)[0].upper()
            if verb in {"BEGIN", "COMMIT", "END", "ROLLBACK", "SAVEPOINT", "RELEASE"}:
                boundaries.append((len(statements), verb))

        def check(execute, sql, params, many, context):
            normalized = " ".join(sql.upper().split())
            if normalized.startswith("SELECT "):
                self.assertNotRegex(normalized, r"\bFOR (NO KEY UPDATE|KEY SHARE|UPDATE|SHARE)\b")
                result = execute(sql, params, many, context)
                statements.append(sql)
                self.assertIs(connection.connection, native)
                if postgres:
                    stamps.add(timestamp())
                else:
                    self.assertTrue(native.in_transaction)
                self.assertEqual(settings(), expected)
                return result

            # settings() issues SHOW/PRAGMA. Only allow its read probes and transaction control.
            self.assertTrue(normalized in {
                "SHOW TRANSACTION_ISOLATION", "SHOW TRANSACTION_READ_ONLY",
                "PRAGMA READ_UNCOMMITTED", "PRAGMA QUERY_ONLY", "BEGIN",
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY",
            } or normalized.startswith(("SAVEPOINT ", "RELEASE SAVEPOINT ", "ROLLBACK TO SAVEPOINT ")), sql)
            return execute(sql, params, many, context)

        if not postgres:
            started = native.in_transaction
            native.set_trace_callback(trace)
        try:
            with connection.execute_wrapper(check):
                report = call()
        finally:
            if not postgres:
                native.set_trace_callback(None)
                self.assertEqual(native.in_transaction, started)
                self.assertFalse([b for b in boundaries if 0 < b[0] < len(statements)], boundaries)
                if started:
                    self.assertFalse([b for b in boundaries if b[1] in {"BEGIN", "COMMIT", "END"}])
            elif not before[0]:
                stamps.add(timestamp())
            self.assertEqual(settings(), before)
            self.assertTrue(statements)
            if postgres:
                self.assertEqual(len(stamps), 1)
        return report, tuple(statements)

    @contextmanager
    def no_external_effects(self):
        # The IANA zone list legitimately reads system files on its first use.
        _named_zones()
        boundaries = (
            "builtins.open", "io.open", "os.open", "socket.socket.connect", "socket.create_connection",
            "socket.socket.sendto", "subprocess.Popen", "django.core.cache.cache.set",
            "django.core.cache.cache.get", "django.core.cache.cache.get_many",
            "django.core.cache.cache.add", "django.core.cache.cache.set_many", "django.core.cache.cache.delete",
            "django.core.cache.cache.clear", "threading.Timer.start", "sched.scheduler.enterabs",
            "django.core.mail.send_mail", "django.core.mail.message.EmailMessage.send",
            "apps.workorders.services.transitions.create_work_order",
        )
        with ExitStack() as stack, self.assertNoLogs("apps", level="DEBUG"):
            actions = {path: stack.enter_context(patch(path)) for path in boundaries}
            actions["on_commit"] = stack.enter_context(patch.object(connection, "on_commit"))
            yield
        self.assertEqual([path for path, action in actions.items() if action.called], [])

    def test_read_only_business_state(self):
        pk = self.asset.pk
        expected = simulation.prepare_plan_review(pk).expected
        key = simulation.submit_plan_review(pk, actor=self.actor, expected=expected).key
        variants = [(kinds, False) for kinds in CASES] + [(("signals",), True), (ALL, True)]
        for state in ("待审", "退回"):
            if state == "退回":
                simulation.decide_plan_review(pk, key=key, action="returned", actor=self.peer, note="请核查")
            for mode in MODES:
                for kinds, blocked in variants:
                    with (self.subTest(state=state, mode=mode, kinds=kinds, blocked=blocked),
                          transaction_mode(mode)):
                        supplied = inputs(kinds)
                        if blocked:
                            supplied = {kind: replace(value, source="") for kind, value in supplied.items()}
                        prepared = simulation.prepare_plan_review(pk)
                        self.assertEqual(prepared.locked, state == "待审")
                        self.assertFalse(ExemptionCounter.objects.filter(version=self.version).exists())
                        before = selection.SelectionQueryTests.business_rows()
                        report, _ = self.observe(partial(read, pk, **supplied))
                        self.assertEqual(report.gaps.simulation.state, state)
                        if blocked:
                            self.assertEqual(report.summary.demand.blocked, 7 if kinds == ALL else 1)
                        self.assertEqual(selection.SelectionQueryTests.business_rows(), before)
                        self.assertEqual(simulation.prepare_plan_review(pk), prepared)

    def check_ownership(self, *, missing):
        pk = uuid4() if missing else self.asset.pk
        for mode in MODES:
            for kinds in CASES:
                call = partial(read, pk, **inputs(kinds))
                for commit in ((None,) if mode == "standalone" else (False, True)):
                    with self.subTest(mode=mode, kinds=kinds, commit=commit):
                        original = self.asset_row.get().name
                        own_name = original + "改"
                        with transaction_mode(mode):
                            if mode == "manual" and connection.vendor == "sqlite":
                                self.assertFalse(connection.connection.in_transaction)
                            if mode != "standalone":
                                if not missing:
                                    first, _ = self.observe(call)
                                    self.assertEqual(first.gaps.current.header.asset.name, original)
                                self.asset_row.update(name=own_name)
                            visible = original if mode == "standalone" else own_name
                            if missing:
                                with self.assertRaises(ValidationError) as error:
                                    self.observe(call)
                                self.assertEqual(error.exception.code, "asset_not_found")
                            else:
                                report, _ = self.observe(call)
                                self.assertEqual(report.gaps.current.header.asset.name, visible)
                                if "documents" in kinds:
                                    self.assertEqual(report.sections.documents.ledger.name, visible)
                            self.assertEqual(self.asset_row.get().name, visible)
                            if mode == "outer":
                                transaction.set_rollback(not commit)
                            elif mode == "manual" and commit:
                                connection.commit()
                        self.assertEqual(self.asset_row.get().name, own_name if commit else original)

    def test_caller_owns_transaction(self):
        self.check_ownership(missing=False)

    def test_outer_transaction_survives_not_found(self):
        self.check_ownership(missing=True)

    def test_database_error_propagates(self):
        def fail_read(execute, sql, params, many, context):
            if not sql.lstrip().upper().startswith("SELECT "):
                return execute(sql, params, many, context)
            try:
                return execute("SELECT * FROM missing_joint_probe_table", (), False, context)
            except DatabaseError as error:
                failures.append(error)
                raise

        for mode in MODES:
            for kinds in CASES:
                with self.subTest(mode=mode, kinds=kinds):
                    failures = []
                    supplied = inputs(kinds)
                    with transaction_mode(mode):
                        if mode != "standalone":
                            self.asset_row.update(name="未提交")
                        with connection.execute_wrapper(fail_read), self.assertRaises(DatabaseError) as caught:
                            read(self.asset.pk, **supplied)
                        self.assertEqual(len(failures), 1)
                        self.assertIs(caught.exception, failures[0])
                        self.assertEqual(connection.get_autocommit(), mode == "standalone")
                        if connection.vendor == "postgresql" and mode != "standalone":
                            # The caller's PostgreSQL transaction is aborted until it rolls back.
                            with self.assertRaises(DatabaseError):
                                self.asset_row.get()
                        else:
                            expected = self.asset.name if mode == "standalone" else "未提交"
                            self.assertEqual(self.asset_row.get().name, expected)
                        if mode == "outer":
                            transaction.set_rollback(True)
                    self.assertEqual(self.asset_row.get().name, self.asset.name)

    def test_no_external_effects(self):
        for mode in MODES:
            for kinds in CASES:
                for missing in (False, True):
                    with self.subTest(mode=mode, kinds=kinds, missing=missing), transaction_mode(mode):
                        call = partial(read, uuid4() if missing else self.asset.pk, **inputs(kinds))
                        before = WorkOrder.objects.count()
                        with self.no_external_effects():
                            if missing:
                                with self.assertRaises(ValidationError) as error:
                                    self.observe(call)
                                self.assertEqual(error.exception.code, "asset_not_found")
                            else:
                                report, _ = self.observe(call)
                                self.assertEqual(report.summary.quality.provided, kinds)
                        self.assertEqual(WorkOrder.objects.count(), before)

    def test_queries_independent_of_candidate_size(self):
        groups = tuple((kind,) for kind in ALL) + (("calendar", "roster", "signals"), ALL)
        for mode in MODES:
            for kinds in groups:
                with self.subTest(mode=mode, kinds=kinds), transaction_mode(mode):
                    samples = []
                    for size in (1, 1000):
                        supplied = inputs(kinds)
                        for kind, value in supplied.items():
                            # Repeat a row that actually matches a plan item.
                            row = value.rows[3 if kind == "roster" else 0]
                            supplied[kind] = replace(value, rows=[row] * size)
                        with patch.object(consistency, "_read_once", wraps=consistency._read_once) as attempts:
                            report, queries = self.observe(partial(read, self.asset.pk, **supplied))
                        quality = report.summary.quality
                        self.assertEqual(quality.provided, kinds)
                        if "calendar" in kinds:
                            self.assertIsNotNone(quality.calendar)
                            self.assertEqual(len(quality.calendar.data.rows), size)
                        if "roster" in kinds:
                            self.assertIsNotNone(quality.roster)
                            self.assertEqual(len(quality.roster.timed.data.rows), size)
                        if "documents" in kinds:
                            self.assertIsNotNone(quality.documents)
                            self.assertEqual(len(quality.documents.data.rows), size)
                        if "signals" in kinds:
                            self.assertIsNotNone(quality.signals)
                            self.assertEqual(len(quality.signals.prepared.rows), size)
                        self.assertEqual(attempts.call_count, 1)
                        samples.append((report.gaps, attempts.call_count, len(queries)))
                    self.assertEqual(samples[0], samples[1])

    def assert_frozen(self, value):
        self.assertNotIsInstance(value, SubmissionVersion)
        ReadOnly.assert_frozen(self, value)

    def test_no_lazy_or_mutable_results(self):
        self.seed_round()
        for mode in MODES:
            for kinds in CASES:
                with self.subTest(mode=mode, kinds=kinds), transaction_mode(mode):
                    supplied = inputs(kinds)
                    old, _ = self.observe(partial(read, self.asset.pk, **supplied))
                    with self.assertNumQueries(0):
                        self.assert_frozen(old)
                        saved = deepcopy(old)
                        with self.assertRaises(FrozenInstanceError):
                            old.rank = 0
                        with self.assertRaises(FrozenInstanceError):
                            old.gaps.current.header.asset.name = "改名"
                        if "documents" in kinds:
                            supplied["documents"].rows[0].models[0] = "X"
                        if "signals" in kinds:
                            supplied["signals"].rows[0].reset = "自动复位"
                        for kind in ("calendar", "roster"):
                            if kind in kinds:
                                supplied[kind].rows.clear()
                    new, _ = self.observe(partial(read, self.asset.pk, **supplied))
                    with self.assertNumQueries(0):
                        self.assertEqual(old, saved)
                        if kinds:
                            self.assertNotEqual(new, old)
                        else:
                            self.assertEqual(new, old)
                        if "documents" in kinds:
                            self.assertEqual(old.sections.documents.catalog.data.rows[0].models, ("Y",))
                            self.assertEqual(new.sections.documents.catalog.data.rows[0].models, ("X",))
