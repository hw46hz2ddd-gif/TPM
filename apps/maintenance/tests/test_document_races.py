from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from unittest import skipUnless
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import connection, connections, transaction
from django.test import TransactionTestCase

from apps.assets.models import Asset
from apps.maintenance import activation_consistency as service, asset_plan_simulation as simulation
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.tests.simulation_fixtures import SHIFT, SimulationFixture
from apps.maintenance.tests.test_document_transactions import settings
from apps.maintenance.tests.test_simulation_read_races import interleave


@contextmanager
def transaction_mode(mode):
    if mode == "manual":
        connection.set_autocommit(False)
        try:
            yield
        finally:
            connection.rollback()
            connection.set_autocommit(True)
    elif mode == "outer":
        with transaction.atomic():
            yield
    else:
        yield


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrent document reads")
class DocumentRaces(SimulationFixture, TransactionTestCase):
    mode = "standalone"

    def source(self):
        self.assertTrue(hasattr(service, "consistent_document_source"))
        return service.consistent_document_source(self.asset.pk)

    def check_views(self, write, needle):
        before = self.source()
        actual = service._read_once
        attempts = []

        def plan(pk):
            result = actual(pk)
            attempts.append(result)
            return result

        with transaction_mode(self.mode):
            previous = settings()
            self.assertEqual(previous, (self.mode == "standalone", "read committed", "off"))
            with patch.object(service, "_read_once", plan):
                during = interleave(self.source, write, needle)
            self.assertEqual(settings(), previous)
        fresh = self.source()
        self.assertEqual(len(attempts), 1 if self.mode == "standalone" else 2)
        self.assertNotEqual(before, fresh)
        self.assertEqual(during, before if self.mode == "standalone" else fresh)
        return before, fresh

    def test_draft(self):
        _, fresh = self.check_views(lambda: self.save(self.choice, expected_number=1), "maintenance_assetplanversion")
        self.assertEqual(fresh[0].current.header.draft_number, 2)

    def test_review(self):
        _, fresh = self.check_views(lambda: self.applicable(self.m), "maintenance_applicabilityreview")
        self.assertEqual(fresh[0].current.header.review_number, 1)

    def test_maintenance_batch(self):
        self.applicable(self.m)
        _, fresh = self.check_views(self.maintain, "maintenance_triggercounter")
        self.assertEqual(fresh[0].current.header.config_number, 1)

    def test_inspection_batch(self):
        self.ready()
        change = TriggerChange(self.other_o, "save", dict(SHIFT, shift_basis="班末"))
        _, fresh = self.check_views(lambda: self.inspect_save(change, number=1), "maintenance_inspectioncounter")
        self.assertEqual(fresh[0].current.header.inspection_number, 2)

    def test_exemption(self):
        self.review(Judgment(self.m, "excluded", "无部件"))
        _, fresh = self.check_views(self.exempt, "maintenance_exemptioncounter")
        self.assertEqual(fresh[0].current.header.exemption_number, 1)

    def test_template(self):
        _, fresh = self.check_views(self.replace_template, "maintenance_templatereview")
        self.assertEqual(fresh[0].current.state, "须重选")

    def test_only_submission_changes(self):
        self.ready()
        pk = self.asset.pk
        expected = simulation.prepare_plan_review(pk).expected
        before, fresh = self.check_views(
            lambda: simulation.submit_plan_review(pk, actor=self.actor, expected=expected), "maintenance_planreviewround")
        self.assertEqual((before[0].simulation.state, fresh[0].simulation.state), ("未模拟送审", "待审"))
        self.assertEqual((before[0].current, before[1]), (fresh[0].current, fresh[1]))

    def test_decision(self):
        self.ready()
        self.seed_round()
        pk = self.asset.pk
        key = simulation.prepare_plan_review(pk).latest_key
        _, fresh = self.check_views(
            lambda: simulation.decide_plan_review(pk, key=key, actor=self.peer, action="checked"),
            "maintenance_planreviewround")
        self.assertEqual(fresh[0].simulation.state, "模拟核对完成")

    def test_ledger(self):
        # Commit after the asset reference, before the standalone ledger projection.
        def rename():
            self.assertEqual(Asset.objects.filter(pk=self.asset.pk).update(name="新名", model="Y"), 1)

        _, fresh = self.check_views(rename, '"assets_asset"')
        self.assertEqual((fresh[0].current.header.asset.name, fresh[1].name, fresh[1].model), ("新名", "新名", "Y"))

    def check_single_field(self, field, changed):
        self.ready()
        pk = self.asset.pk
        Asset.objects.filter(pk=pk).update(model="X", manufacturer="甲")

        def update():
            self.assertEqual(Asset.objects.filter(pk=pk).update(**{field: changed}), 1)

        # Commit between the shared and dedicated reads for a standalone snapshot.
        # Caller transactions need the first ledger observation before the commit.
        needle = '"assets_asset"' if self.mode == "standalone" else '"assets_asset"."manufacturer"'
        before, fresh = self.check_views(update, needle)
        self.assertEqual((before[1].model, before[1].manufacturer), ("X", "甲"))
        self.assertEqual(fresh, (before[0], replace(before[1], **{field: changed})))

    def test_f5_only_model_changes(self):
        self.check_single_field("model", "Y")

    def test_f5_only_manufacturer_changes(self):
        self.check_single_field("manufacturer", "乙")


class OuterDocumentRaces(DocumentRaces):
    mode = "outer"


class ManualDocumentRaces(DocumentRaces):
    mode = "manual"


@contextmanager
def independent_commits():
    def configure():
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '5s'")
            cursor.execute("SET statement_timeout = '10s'")

    with ThreadPoolExecutor(max_workers=1) as pool:
        def run(write):
            return pool.submit(write).result(timeout=20)

        try:
            run(configure)
            yield run
        finally:
            run(connections.close_all)


@skipUnless(connection.vendor == "postgresql", "PostgreSQL interleaved commits")
class OuterDocumentABA(SimulationFixture, TransactionTestCase):
    mode = "outer"

    def check_aba(self, field, changed, second):
        self.assertTrue(hasattr(service, "consistent_document_source"))
        self.ready()
        pk = self.asset.pk
        Asset.objects.filter(pk=pk).update(model="X", manufacturer="甲")
        before = service.consistent_document_source(pk)
        original = before[1]
        expected = simulation.prepare_plan_review(pk).expected
        real_ledger, real_plan = service.read_ledger, service._read_once
        ledgers, plans = [], []

        def update(value):
            assets = Asset.objects.filter(pk=pk)
            self.assertEqual(assets.update(**{field: value}), 1)
            self.assertEqual(assets.get().updated_at, original.updated_at)

        def ledger(asset_id):
            row = real_ledger(asset_id)
            ledgers.append(row)
            index = len(ledgers)
            if index <= 2 or (second == "repeat" and index in (4, 5)):
                value = changed if index in (1, 4) else getattr(original, field)
                commit(lambda: update(value))
            elif index == 4 and second == "submit":
                # The second plan point is already fixed. Only the submission changes.
                commit(lambda: simulation.submit_plan_review(pk, actor=self.actor, expected=expected))
            return row

        def plan(asset_id):
            result = real_plan(asset_id)
            plans.append((len(ledgers), result))
            return result

        with transaction_mode(self.mode), independent_commits() as commit:
            self.assertEqual(settings(), (False, "read committed", "off"))
            with patch.object(service, "read_ledger", ledger), patch.object(service, "_read_once", plan):
                if second == "stable":
                    pair = service.consistent_document_source(pk)
                else:
                    with self.assertRaises(ValidationError) as caught:
                        service.consistent_document_source(pk)
                    self.assertEqual(caught.exception.code, "documents_changed")
                    self.assertEqual(caught.exception.messages, ["读取期间设备台账或计划资料已发生变化，请刷新后重新预检。"])
            self.assertEqual(settings(), (False, "read committed", "off"))

        fresh = service.consistent_document_source(pk)
        other = replace(original, **{field: changed})
        middle = other if second == "repeat" else original
        self.assertEqual(ledgers, [original, other, original, original, middle, original])
        self.assertEqual([index for index, _ in plans], [1, 4])
        self.assertEqual([service.build_report(*data) for _, data in plans], [before[0], fresh[0]])
        self.assertEqual(before[1], fresh[1])
        if second == "submit":
            self.assertEqual((before[0].simulation.state, fresh[0].simulation.state), ("未模拟送审", "待审"))
            self.assertEqual(before[0].current, fresh[0].current)
        else:
            self.assertEqual(before, fresh)
        if second == "stable":
            self.assertEqual(pair, fresh)
            self.assertIs(pair[1], ledgers[4])

    def test_f5_model_recovers(self):
        self.check_aba("model", "Y", "stable")

    def test_f5_manufacturer_recovers(self):
        self.check_aba("manufacturer", "乙", "stable")

    def test_f5_model_repeats(self):
        self.check_aba("model", "Y", "repeat")

    def test_f5_manufacturer_repeats(self):
        self.check_aba("manufacturer", "乙", "repeat")

    def test_f5_model_then_submission(self):
        self.check_aba("model", "Y", "submit")

    def test_f5_manufacturer_then_submission(self):
        self.check_aba("manufacturer", "乙", "submit")


class ManualDocumentABA(OuterDocumentABA):
    mode = "manual"
