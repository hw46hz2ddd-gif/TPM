from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.assets.models import Asset
from apps.maintenance import activation_consistency as service, document_source
from apps.maintenance.document_source import Ledger
from apps.maintenance.models import (
    ApplicabilityItem, ApplicabilityReview, InspectionBatch, InspectionCounter, PlanReviewDecision, PlanReviewRound,
)
from apps.maintenance.tests.simulation_fixtures import SimulationFixture


class DocumentConsistencyTests(SimulationFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.ready()
        self.pk = self.asset.pk
        self.assets = Asset.objects.filter(pk=self.pk)
        self.assets.update(model="X", manufacturer="甲")
        self.asset.refresh_from_db()

    def test_ledger_is_one_raw_projection(self):
        self.assertTrue(hasattr(document_source, "read_ledger"))
        self.assets.update(model=" X ", manufacturer=" 甲 ")
        with self.assertNumQueries(1):
            ledger = document_source.read_ledger(self.pk)
        self.assertEqual(ledger, Ledger(
            self.pk, self.asset.asset_code, self.asset.name, " X ", " 甲 ", self.asset.updated_at,
        ))
        for key in (str(self.pk), None, uuid4()):
            self.assertEqual(self.error_code(document_source.read_ledger, key), "asset_not_found")

    def pair(self):
        return service._checked_pair(self.pk, with_ledger=True)

    @contextmanager
    def observe(self, *, ledger_changes=None, plan_changes=None):
        ledgers, attempts = [], []
        read_ledger, read_plan = service.read_ledger, service._read_once

        def read_with_change(read, pk, change):
            if change is None:
                return read(pk)
            with transaction.atomic():
                change()
                value = read(pk)
                transaction.set_rollback(True)
                return value

        def ledger(pk):
            change = (ledger_changes or {}).get(len(ledgers) + 1)
            value = read_with_change(read_ledger, pk, change)
            ledgers.append(value)
            return value

        def plan(pk):
            attempts.append(len(ledgers))
            return read_with_change(read_plan, pk, (plan_changes or {}).get(len(attempts)))

        with patch.object(service, "read_ledger", ledger), patch.object(service, "_read_once", plan):
            yield ledgers, attempts

    def test_stable_pair_returns_middle_ledger_with_same_asset(self):
        self.assertTrue(hasattr(service, "_checked_pair"))
        fresh = service._checked_gaps(self.pk)
        with self.observe() as (seen, attempts):
            gaps, ledger = self.pair()
        self.assertEqual(gaps, fresh)
        self.assertEqual(attempts, [1])
        self.assertEqual(len(seen), 3)
        self.assertIs(ledger, seen[1])
        asset = gaps.current.header.asset
        for value in seen:
            self.assertEqual((value.id, value.asset_code, value.name), (asset.id, asset.asset_code, asset.name))

    def test_drift_at_either_endpoint_discards_whole_pair(self):
        fresh = self.pair()
        for index in (1, 3):
            with self.subTest(index=index):
                with self.observe(ledger_changes={index: lambda: self.assets.update(model="Y")}) as (seen, attempts):
                    pair = self.pair()
                self.assertEqual(attempts, [1, 4])
                self.assertEqual(pair, fresh)
                self.assertIs(pair[1], seen[4])

    def test_f5_compare_used_ledger_even_when_endpoints_agree(self):
        fresh_gaps = service._checked_gaps(self.pk)
        stable = document_source.read_ledger(self.pk)
        for change in (
            {"model": "Y"}, {"manufacturer": "乙"}, {"model": "Y", "manufacturer": "乙"},
            {"updated_at": stable.updated_at + timedelta(seconds=1)}, {"name": "临时"}, {"asset_code": "T7"},
        ):
            with self.subTest(change=change):
                with self.observe(ledger_changes={2: lambda: self.assets.update(**change)}) as (seen, attempts):
                    gaps, ledger = self.pair()
                self.assertEqual([v.model for v in seen], ["X", change.get("model", "X"), "X", "X", "X", "X"])
                self.assertEqual([v.manufacturer for v in seen],
                                 ["甲", change.get("manufacturer", "甲"), "甲", "甲", "甲", "甲"])
                self.assertEqual(seen, [stable, replace(stable, **change), stable, stable, stable, stable])
                self.assertEqual(attempts, [1, 4])
                self.assertEqual((gaps, ledger), (fresh_gaps, stable))
                self.assertIs(ledger, seen[4])

    def test_one_budget_across_both_sources(self):
        def change():
            self.assets.update(model="Y")

        for source in ("ledger", "plan"):
            ledgers, plans = {2: change}, {}
            if source == "ledger":
                ledgers[5] = change
            else:
                plans[2] = lambda: InspectionCounter._writer.update(number=3)
            with self.subTest(source=source):
                with self.observe(ledger_changes=ledgers, plan_changes=plans) as (seen, attempts):
                    with self.assertRaises(ValidationError) as caught:
                        self.pair()
                self.assertEqual(attempts, [1, 4])
                self.assertEqual(len(seen), 6)
                self.assertEqual(caught.exception.code, "documents_changed")
                self.assertEqual(caught.exception.messages, ["读取期间设备台账或计划资料已发生变化，请刷新后重新预检。"])

    def test_consistently_mismatched_ledger_cannot_be_paired_with_report(self):
        for field, value in (("id", uuid4()), ("asset_code", "T7"), ("name", "另一台")):
            def mismatched(pk):
                return replace(document_source.read_ledger(pk), **{field: value})

            with self.subTest(field=field), patch.object(service, "read_ledger", mismatched):
                with self.observe() as (_, attempts):
                    self.assertEqual(self.error_code(self.pair), "documents_changed")
                self.assertEqual(attempts, [1, 4])

    def assert_plan_retry(self, change):
        fresh = self.pair()
        with self.observe(plan_changes={1: change}) as (seen, attempts):
            pair = self.pair()
        self.assertEqual(attempts, [1, 4])
        self.assertEqual(pair, fresh)
        self.assertIs(pair[1], seen[4])

    def test_plan_changes_discard_the_ledger_too(self):
        self.seed_round("returned")
        for change in (
            lambda: InspectionCounter._writer.update(number=3),
            lambda: InspectionBatch._writer.update(number=2),
            lambda: ApplicabilityReview._writer.update(number=7),
            lambda: PlanReviewDecision._writer.update(note="短暂修改"),
            lambda: PlanReviewRound._writer.update(payload={}),
            self.replace_template,
        ):
            with self.subTest(change=change):
                self.assert_plan_retry(change)

    def test_submission_after_actual_read_displaces_first_pair(self):
        read_plan = service._read_once

        def submit_after_read(pk):
            pair = read_plan(pk)
            if pair[1].summary is None:
                with service.collect():  # Keep the fixture's reads out of this attempt.
                    self.seed_round()
            return pair

        with patch.object(service, "_read_once", submit_after_read), self.observe() as (seen, attempts):
            report, ledger = self.pair()
        self.assertEqual(attempts, [1, 4])
        self.assertEqual(report.simulation.state, "待审")
        self.assertEqual((report, ledger), self.pair())
        self.assertIs(ledger, seen[4])

    def test_template_only_in_historical_snapshot(self):
        self.seed_round("checked")
        self.save(self.extra, expected_number=2, expected_round=1)
        self.assert_plan_retry(self.replace_template)

    def test_diagnostic_requires_second_facts_check(self):
        self.assert_plan_retry(lambda: ApplicabilityItem._writer.filter(plan_item_id=self.m).update(note=""))
        ApplicabilityItem._writer.filter(plan_item_id=self.m).update(note="")
        with self.observe() as (_, attempts):
            report, _ = self.pair()
        self.assertEqual(attempts, [1])
        self.assertIsNone(report.current.header.review_number)

    def test_damage_is_not_churn(self):
        self.seed_round()
        PlanReviewRound._writer.update(payload={})
        with self.observe() as (_, attempts):
            report, _ = self.pair()
        self.assertEqual((attempts, report.comparison.extent), ([1], "无法对照"))
        self.assertIsNone(report.simulation.snapshot)

    def test_database_error_is_not_retried(self):
        def fail():
            raise DatabaseError("读取失败")

        with self.observe(plan_changes={1: fail}) as (_, attempts):
            with self.assertRaises(DatabaseError):
                self.pair()
        self.assertEqual(attempts, [1])

    def test_legacy_path_never_reads_ledger(self):
        with CaptureQueriesContext(connection) as queries:
            gaps, _ = self.pair()

        def drift():
            self.assets.update(name="临时")

        with patch.object(service, "read_ledger", side_effect=AssertionError):
            with self.assertNumQueries(len(queries) - 3):
                legacy = service._checked_gaps(self.pk)
            self.assertIsInstance(legacy, service.GapReport)
            self.assertEqual(legacy, gaps)
            with self.observe(plan_changes={1: drift, 2: drift}) as (seen, attempts):
                with self.assertRaises(ValidationError) as caught:
                    service._checked_gaps(self.pk)
        self.assertEqual(seen, [])
        self.assertEqual(attempts, [0, 0])
        self.assertEqual(caught.exception.code, "activation_gaps_changed")
        self.assertEqual(caught.exception.messages, ["读取期间设备计划资料已变化，请刷新后重试。"])
