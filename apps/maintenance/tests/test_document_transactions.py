from dataclasses import replace
from unittest.mock import patch

from django.db import connection, transaction
from django.test import TransactionTestCase

from apps.assets.models import Asset
from apps.maintenance import activation_consistency as service
from apps.maintenance.tests.simulation_fixtures import SimulationFixture


def settings():
    with connection.cursor() as cursor:
        if connection.vendor == "postgresql":
            cursor.execute("SHOW transaction_isolation")
            isolation = cursor.fetchone()[0]
            cursor.execute("SHOW transaction_read_only")
        else:
            cursor.execute("PRAGMA read_uncommitted")
            isolation = cursor.fetchone()[0]
            cursor.execute("PRAGMA query_only")
        return connection.get_autocommit(), isolation, cursor.fetchone()[0]


class DocumentTransactions(SimulationFixture, TransactionTestCase):
    def read_observed(self):
        self.assertTrue(hasattr(service, "consistent_document_source"))
        selected = []
        transactions = set()
        previous = settings()

        def observe(execute, sql, params, many, context):
            result = execute(sql, params, many, context)
            if sql.lstrip().upper().startswith("SELECT "):
                if connection.vendor == "sqlite":
                    self.assertTrue(connection.connection.in_transaction)
                else:
                    # Bypass the wrapper for this probe to avoid recursive observation.
                    with connection.connection.cursor() as cursor:
                        cursor.execute("SELECT transaction_timestamp()")
                        transactions.add(cursor.fetchone()[0])
                selected.append(settings())
            return result

        with connection.execute_wrapper(observe):
            report, ledger = service.consistent_document_source(self.asset.pk)
        self.assertEqual(settings(), previous)
        expected = (False, *previous[1:])
        if connection.vendor == "postgresql" and previous[0]:
            expected = (False, "repeatable read", "on")
        self.assertEqual(set(selected), {expected})
        if connection.vendor == "postgresql":
            self.assertEqual(len(transactions), 1)
        self.assertEqual(ledger.name, report.current.header.asset.name)
        return ledger.name

    def test_standalone_snapshot(self):
        self.ready()
        self.assertEqual(self.read_observed(), self.asset.name)

    def test_outer_transaction_belongs_to_caller(self):
        with transaction.atomic():
            Asset.objects.filter(pk=self.asset.pk).update(name="临时值")
            self.assertEqual(self.read_observed(), "临时值")
            transaction.set_rollback(True)
        self.assertEqual(self.read_observed(), self.asset.name)

    def test_manual_can_read_before_first_write_and_rollback(self):
        connection.set_autocommit(False)
        try:
            if connection.vendor == "sqlite":
                self.assertFalse(connection.connection.in_transaction)
            self.assertEqual(self.read_observed(), self.asset.name)
            Asset.objects.filter(pk=self.asset.pk).update(name="临时值")
            self.assertEqual(self.read_observed(), "临时值")
        finally:
            connection.rollback()
            connection.set_autocommit(True)
        self.assertEqual(self.read_observed(), self.asset.name)

    def test_standalone_mismatched_asset_discards_whole_pair(self):
        original = service.read_ledger
        read_once = service._read_once
        attempts = []

        def plan(pk):
            result = read_once(pk)
            attempts.append(result)
            return result

        def mismatched(pk):
            return replace(original(pk), name="另一台设备")

        with patch.object(service, "read_ledger", mismatched), patch.object(service, "_read_once", plan):
            self.assertEqual(self.error_code(service.consistent_document_source, self.asset.pk), "documents_changed")
        self.assertEqual(len(attempts), 2)
