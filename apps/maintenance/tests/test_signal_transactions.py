from importlib.util import find_spec
from uuid import uuid4

from django.db import DatabaseError, connection, transaction
from django.test import TransactionTestCase

from apps.assets.models import Asset

from .signal_fixtures import sig01
from .signal_plan_fixtures import SignalPlanFixture
from .test_document_transactions import settings


class SignalTransactions(SignalPlanFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.signal_draft()
        self.asset_row = Asset.objects.filter(pk=self.asset.pk)

    def read_observed(self):
        self.assertIsNotNone(find_spec("apps.maintenance.asset_plan_signals"))
        from ..asset_plan_signals import preflight_plan_signals

        previous = settings()
        selected = []
        timestamps = set()

        def observe(execute, sql, params, many, context):
            result = execute(sql, params, many, context)
            if sql.lstrip().upper().startswith("SELECT "):
                if connection.vendor == "postgresql":
                    with connection.connection.cursor() as cursor:
                        cursor.execute("SELECT transaction_timestamp()")
                        timestamps.add(cursor.fetchone()[0])
                else:
                    self.assertTrue(connection.connection.in_transaction)
                selected.append(settings())
            return result

        with connection.execute_wrapper(observe):
            report = preflight_plan_signals(self.asset.pk, candidate=sig01())
        self.assertEqual(settings(), previous)
        expected = (False, *previous[1:])
        if connection.vendor == "postgresql":
            self.assertEqual(len(timestamps), 1)
            if previous[0]:
                expected = (False, "repeatable read", "on")
        self.assertTrue(selected)
        self.assertEqual(set(selected), {expected})
        self.assertEqual(report.counts, (2, 1, 1, 0))
        return report.gaps.current.header.asset.name

    def test_transaction_ownership(self):
        original = self.asset.name
        self.assertEqual(self.read_observed(), original)
        with transaction.atomic():
            self.asset_row.update(name="临时值")
            self.assertEqual(self.read_observed(), "临时值")
            transaction.set_rollback(True)
        self.assertEqual(self.read_observed(), original)

        connection.set_autocommit(False)
        try:
            if connection.vendor == "sqlite":
                self.assertFalse(connection.connection.in_transaction)
            self.assertEqual(self.read_observed(), original)
            self.asset_row.update(name="临时值")
            self.assertEqual(self.read_observed(), "临时值")
            connection.rollback()
            self.assertEqual(self.read_observed(), original)
            self.asset_row.update(name="已提交")
            self.assertEqual(self.read_observed(), "已提交")
            connection.commit()
        finally:
            connection.rollback()
            connection.set_autocommit(True)
        self.assertEqual(self.read_observed(), "已提交")

    def test_failure_keeps_caller_transaction(self):
        from ..asset_plan_signals import preflight_plan_signals

        def check_failure():
            self.asset_row.update(name="临时值")
            previous = settings()
            code = self.error_code(preflight_plan_signals, uuid4(), candidate=sig01())
            self.assertEqual(code, "asset_not_found")
            self.assertEqual(settings(), previous)
            self.assertEqual(self.asset_row.get().name, "临时值")

        with transaction.atomic():
            check_failure()
            transaction.set_rollback(True)
        self.assertEqual(self.asset_row.get().name, self.asset.name)

        connection.set_autocommit(False)
        try:
            check_failure()
        finally:
            connection.rollback()
            connection.set_autocommit(True)
        self.assertEqual(self.asset_row.get().name, self.asset.name)

    def test_database_error_propagates(self):
        from ..asset_plan_signals import preflight_plan_signals

        failure = DatabaseError("读取失败")
        attempts = []

        def fail_read(execute, sql, params, many, context):
            if sql.lstrip().upper().startswith("SELECT "):
                attempts.append(sql)
                raise failure
            return execute(sql, params, many, context)

        previous = settings()
        with connection.execute_wrapper(fail_read), self.assertRaises(DatabaseError) as caught:
            preflight_plan_signals(self.asset.pk, candidate=sig01())
        self.assertIs(caught.exception, failure)
        self.assertEqual(len(attempts), 1)
        self.assertEqual(settings(), previous)
