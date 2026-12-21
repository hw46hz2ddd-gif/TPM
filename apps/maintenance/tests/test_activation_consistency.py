from unittest import skipUnless
from unittest.mock import patch

from django.db import connection, transaction
from django.test import TestCase, TransactionTestCase

from apps.maintenance import activation_consistency as service
from apps.maintenance.models import (
    ApplicabilityItem, ApplicabilityReview, CatalogReview, InspectionBatch, InspectionCounter, PlanReviewDecision, PlanReviewRound,
)
from apps.maintenance.tests.simulation_fixtures import SimulationFixture


class EvidenceTests(SimulationFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.ready()

    def assert_retried(self, mutate):
        pk = self.asset.pk
        stable = service._checked_gaps(pk)
        original = service._read_once
        calls = []

        def transient(asset_id):
            calls.append(1)
            if len(calls) > 1:
                return original(asset_id)
            with transaction.atomic():
                mutate()
                observed = original(asset_id)
                transaction.set_rollback(True)
                return observed

        with patch.object(service, "_read_once", transient):
            self.assertEqual(service._checked_gaps(pk), stable)
        self.assertEqual(len(calls), 2)

    def test_transient_evidence(self):
        self.seed_round("returned")
        for mutation in (
            lambda: PlanReviewRound._writer.update(payload={}),
            lambda: PlanReviewDecision._writer.update(note="短暂修改"),
            lambda: InspectionBatch._writer.update(change_reason="短暂损坏"),
            lambda: InspectionCounter._writer.all().delete(),
            lambda: ApplicabilityReview._writer.update(number=7),
            lambda: CatalogReview._writer.filter(pk=self.version.review_id).update(round_no=9),
        ):
            with self.subTest(change=mutation.__code__.co_firstlineno):
                self.assert_retried(mutation)

    def test_transient_diagnostics_and_approval_without_round(self):
        self.assert_retried(lambda: CatalogReview._writer.filter(pk=self.version.review_id).update(round_no=9))
        InspectionCounter._writer.update(number=3)
        self.assert_retried(lambda: InspectionCounter._writer.update(number=4))
        self.assert_retried(lambda: InspectionBatch._writer.update(number=2))

    def test_shared_diagnostic_does_not_mask_review_or_catalog_number(self):
        ApplicabilityItem._writer.filter(plan_item_id=self.m).update(note="")
        self.assertIsNone(service._checked_gaps(self.asset.pk).current.header.review_number)
        for mutation in (
            lambda: ApplicabilityReview._writer.update(number=7),
            lambda: CatalogReview._writer.filter(pk=self.version.review_id).update(round_no=9),
            self.replace_template,
        ):
            with self.subTest(change=mutation):
                self.assert_retried(mutation)

    def test_original_template_even_when_removed(self):
        self.seed_round("checked")
        self.save(self.extra, expected_number=2, expected_round=1)
        self.assert_retried(self.replace_template)

    def test_persistent_damage_and_churn(self):
        self.seed_round()
        PlanReviewRound._writer.update(payload={})
        original = service._read_once
        with patch.object(service, "_read_once", wraps=original) as reads:
            report = service._checked_gaps(self.asset.pk)
        self.assertEqual((reads.call_count, report.comparison.extent), (1, "无法对照"))
        calls = []

        def churn(pk):
            calls.append(1)
            self.asset.name += "改"
            self.asset.save()
            return original(pk)

        with patch.object(service, "_read_once", churn):
            code = self.error_code(service._checked_gaps, self.asset.pk)
        self.assertEqual((code, len(calls)), ("activation_gaps_changed", 2))


class TransactionTests(SimulationFixture, TransactionTestCase):
    def test_manual_transaction(self):
        self.ready()
        selected = []

        def observe(execute, sql, params, many, context):
            if sql.strip().upper().startswith("SELECT "):
                selected.append(connection.connection.in_transaction if connection.vendor == "sqlite"
                                else not connection.get_autocommit())
            return execute(sql, params, many, context)

        def level():
            with connection.cursor() as c:
                c.execute("SHOW transaction_isolation" if connection.vendor == "postgresql"
                          else "PRAGMA read_uncommitted")
                return c.fetchone()[0]

        original, mode = self.asset.name, level()
        connection.set_autocommit(False)
        try:
            with connection.execute_wrapper(observe):
                service.consistent_gaps(self.asset.pk)
            self.assertTrue(selected and all(selected))
            self.asset.name = "临时值"
            self.asset.save()
            with transaction.atomic():
                result = service.consistent_gaps(self.asset.pk)
            self.assertEqual(result.current.header.asset.name, "临时值")
            self.assertEqual((connection.get_autocommit(), level()), (False, mode))
        finally:
            connection.rollback()
            connection.set_autocommit(True)
        self.asset.refresh_from_db()
        self.assertEqual(self.asset.name, original)

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL snapshot settings")
    def test_standalone_postgres(self):
        original = service._read_once
        observed = []

        def inspect(asset_id):
            with connection.cursor() as c:
                c.execute("SELECT current_setting('transaction_isolation'), current_setting('transaction_read_only')")
                observed.append(c.fetchone())
            return original(asset_id)

        with patch.object(service, "_read_once", inspect):
            service.consistent_gaps(self.asset.pk)
        self.assertEqual(observed, [("repeatable read", "on")])
