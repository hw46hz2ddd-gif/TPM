from dataclasses import replace
from unittest.mock import Mock, patch

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.test import TestCase, TransactionTestCase

from apps.maintenance import legacy_preflight as service
from apps.maintenance.legacy_consistency import checked_batch, coordinates
from apps.maintenance.legacy_rows import prepare_rows
from apps.maintenance.models import InspectionCounter
from apps.maintenance.tests.test_legacy_drafts import LegacyFixture, OPERATOR
from apps.maintenance.tests.test_legacy_rows import ROW


class ConsistencyTests(LegacyFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.key_id = self.catalog_a.pk
        self.rows = prepare_rows(self.key_id, (ROW, replace(OPERATOR, row_number=3),
                                               replace(ROW, asset_code="B", row_number=4)))

    def batch(self):
        return service.read_batch(self.key_id, self.rows)

    def retry(self, first):
        fresh = self.batch()
        read = Mock(side_effect=(first, fresh))
        result = checked_batch(self.key_id, self.rows, read)
        self.assertEqual((read.call_count, result), (2, fresh.report))

    def test_stale_middle(self):
        batch = self.batch()
        report = batch.drafts[self.asset.pk]
        for field in ("inspection_number", "config_number", "review_number", "exemption_number", "draft_number"):
            with self.subTest(field=field):
                stale = replace(report, **{field: 456})
                self.retry(replace(batch, drafts={self.asset.pk: stale}))
        self.retry(replace(batch, owners=batch.owners[:-1]))
        self.retry(replace(batch, catalog=replace(batch.catalog, approved=None)))
        self.retry(replace(batch, drafts={}))

    def change_once(self, change):
        def changing(key, rows):
            result = service.read_batch(key, rows)
            if read.call_count == 1:
                change()
            return result

        read = Mock(side_effect=changing)
        result = checked_batch(self.key_id, self.rows, read)
        self.assertEqual((result, read.call_count), (self.batch().report, 2))
        return result

    def test_diagnostic_retry(self):
        result = self.change_once(lambda: self.make_asset("B"))
        self.assertEqual((len(result.unassigned), result.groups[1].header.draft_number), (0, 0))

    def test_rename(self):
        def change():
            self.asset.asset_code = "C"
            self.asset.save()
        self.assertEqual(len(self.change_once(change).unassigned), 3)

    def test_catalog_state(self):
        catalog = self.catalog(("001", "读数"), ("002", "补充"))
        self.key_id = catalog.pk
        self.change_once(lambda: self.start(catalog))

    def test_damaged_side(self):
        self.applicable(self.m, self.o)
        InspectionCounter._writer.bulk_create([InspectionCounter(version=self.version, number=3)])
        result = self.change_once(lambda: self.configure(self.m))
        self.assertEqual(result.groups[0].rows[1].draft.config_state, "unverified")

    def test_stale_redacted_diagnosis(self):
        self.applicable(self.o)
        with transaction.atomic():
            InspectionCounter._writer.bulk_create([InspectionCounter(version=self.version, number=3)])
            damaged = self.batch()
            self.assertIsNone(damaged.drafts[self.asset.pk].inspection_number)
            stable = Mock(return_value=damaged)
            result = checked_batch(self.key_id, self.rows, stable)
            self.assertEqual((stable.call_count, result.groups[0].rows[1].draft.config_state), (1, "unverified"))
            transaction.set_rollback(True)
        self.assertEqual(self.batch().report.groups[0].rows[1].draft.config_state, "empty")
        self.retry(damaged)

    def test_unavailable_middle_round_does_not_match_another_rejection(self):
        catalog = self.catalog(("001", "读数"), ("002", "增加"))
        self.key_id = catalog.pk
        self.decide(self.start(catalog), passed=False)
        with transaction.atomic():
            self.start(catalog, 1)
            interim = self.batch()
            transaction.set_rollback(True)
        self.retry(interim)

    def test_same_number_different_tail(self):
        self.applicable(self.m)
        self.configure(self.m)
        before = coordinates(self.key_id, self.rows)
        actual = before.drafts[self.asset.pk]
        tail = replace(actual, config_tail=(actual.config_tail[0]+1, 1))
        other = replace(before, drafts={self.asset.pk: tail})
        with patch("apps.maintenance.legacy_consistency.coordinates", side_effect=[before, other, before, before]):
            read = Mock(wraps=service.read_batch)
            result = checked_batch(self.key_id, self.rows, read)
            self.assertEqual((read.call_count, result), (2, self.batch().report))

    def test_stale_middle_tail_with_same_number(self):
        self.applicable(self.m)
        self.configure(self.m)
        current = coordinates(self.key_id, self.rows)
        actual = current.drafts[self.asset.pk]
        different = replace(actual, config_tail=(actual.config_tail[0] + 1, actual.config_number))
        earlier = replace(current, drafts={self.asset.pk: different})
        with patch("apps.maintenance.legacy_consistency.coordinates", side_effect=[earlier, earlier, current, current]):
            read = Mock(wraps=service.read_batch)
            result = checked_batch(self.key_id, self.rows, read)
        self.assertEqual((read.call_count, result), (2, self.batch().report))

    def test_input_is_frozen_once(self):
        original = {"basis": "原稿"}
        actual = service.read_batch

        def mutate(key, rows):
            result = actual(key, rows)
            original.clear()
            if read.call_count == 1:
                self.asset.name = "已修改"
                self.asset.save()
            return result

        with (patch.object(service, "read_batch", side_effect=mutate) as read,
              patch.object(service, "consistent_batch", checked_batch)):
            report = service.preflight_legacy_plans(catalog_id=self.key_id, rows=(replace(ROW, parameters=original),))
        self.assertEqual((read.call_count, dict(report.groups[0].rows[0].row.values)), (2, {"basis": "原稿"}))

    def test_never_stable(self):
        def change(key, rows):
            batch = service.read_batch(key, rows)
            self.asset.name += "变"
            self.asset.save()
            return batch
        read = Mock(side_effect=change)
        with self.assertRaises(ValidationError) as ctx:
            checked_batch(self.key_id, self.rows, read)
        self.assertEqual((ctx.exception.code, read.call_count), ("preflight_changed", 2))

    def test_missing_asset_only_retried_on_proven_change(self):
        failure = ValidationError("missing", code="asset_not_found")
        with self.assertRaises(ValidationError) as ctx:
            checked_batch(self.key_id, self.rows, Mock(side_effect=failure))
        self.assertIs(ctx.exception, failure)
        with patch("apps.maintenance.asset_plan_readiness._read_once", side_effect=ValidationError("x", code="other")):
            with self.assertRaises(ValidationError) as ctx:
                checked_batch(self.key_id, self.rows, service.read_batch)
        self.assertEqual(ctx.exception.code, "other")

    def test_connection(self):
        def state():
            with connection.cursor() as cursor:
                cursor.execute("SHOW transaction_isolation" if connection.vendor == "postgresql"
                               else "PRAGMA read_uncommitted")
                return connection.get_autocommit(), cursor.fetchone()[0]

        original = self.asset.name
        with transaction.atomic():
            self.asset.name = "事务内"
            self.asset.save()
            before = state()
            result = service.preflight_legacy_plans(catalog_id=self.key_id, rows=(ROW,))
            self.assertEqual((result.groups[0].asset.name, state()), ("事务内", before))
            transaction.set_rollback(True)
        self.asset.refresh_from_db()
        self.assertEqual(self.asset.name, original)


class ManualTransactionTests(LegacyFixture, TransactionTestCase):
    def test_single_snapshot_with_manual_autocommit(self):
        in_transaction = []

        def observe(execute, sql, params, many, context):
            if sql.strip().upper().startswith("SELECT "):
                if connection.vendor == "sqlite":
                    in_transaction.append(connection.connection.in_transaction)
            return execute(sql, params, many, context)

        connection.set_autocommit(False)
        try:
            with connection.execute_wrapper(observe):
                result = service.preflight_legacy_plans(catalog_id=self.catalog_a.pk, rows=(ROW,))
            self.assertEqual(result.groups[0].header.draft_number, 1)
            if connection.vendor == "sqlite":
                self.assertTrue(in_transaction and all(in_transaction))
            self.assertFalse(connection.get_autocommit())
            self.asset.name = "未提交"
            self.asset.save()
            current = service.preflight_legacy_plans(catalog_id=self.catalog_a.pk, rows=(ROW,))
            self.assertEqual(current.groups[0].asset.name, "未提交")
        finally:
            connection.rollback()
            connection.set_autocommit(True)
        self.asset.refresh_from_db()
        self.assertNotEqual(self.asset.name, "未提交")
