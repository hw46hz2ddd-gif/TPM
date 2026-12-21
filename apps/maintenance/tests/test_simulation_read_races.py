from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest import skipUnless
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import connection, connections, transaction
from django.test import TestCase, TransactionTestCase

from apps.maintenance import asset_plan_simulation as service
from apps.maintenance.models import InspectionCounter, PlanItem, PlanReviewDecision
from apps.maintenance.simulation_consistency import Observation, checked_read, coordinates
from apps.maintenance.tests.simulation_fixtures import SimulationFixture


class CoordinateTests(SimulationFixture, TestCase):
    def test_original_templates_survive_damaged_live_selection(self):
        self.ready()
        self.seed_round("returned")
        pk = self.asset.pk
        original = service.read_plan_review(pk, number=1)
        wrong = PlanItem.objects.get(pk=self.m).template_item_id
        PlanItem._writer.filter(pk=self.other_o).update(template_item_id=wrong)
        with patch.object(service, "consistent_read", checked_read):
            detail = service.read_plan_review(pk, number=1)
        self.assertEqual(detail.snapshot, original.snapshot)
        self.assertEqual(len(detail.current.templates), 2)
        self.assertEqual(detail.current.templates, original.current.templates)
        self.assertEqual(detail.current.source_state, "当前来源无法核实")

    def test_middle_changed(self):
        self.ready()
        row = self.seed_round("returned")
        pk = self.asset.pk
        original = coordinates(pk, 1)
        for update in (lambda: InspectionCounter._writer.update(number=3),
                       lambda: PlanReviewDecision._writer.filter(round=row).update(note="旧值")):
            with transaction.atomic():
                update()
                middle = coordinates(pk, 1)
                transaction.set_rollback(True)
            self.assertNotEqual(middle, original)
            attempts = iter([Observation("过期", middle), Observation("最新", original)])
            self.assertEqual(checked_read(pk, number=1, read=lambda: next(attempts)), "最新")

    def test_churn(self):
        calls = []

        def changing():
            self.asset.name += "变"
            self.asset.save()
            calls.append(1)
            return Observation("混合", coordinates(self.asset.pk, None))

        code = self.error_code(checked_read, self.asset.pk, number=None, read=changing)
        self.assertEqual((len(calls), code), (2, "simulation_changed"))

    def test_stable_error(self):
        calls = []

        def fail():
            calls.append(1)
            raise ValidationError("错误", code="other")

        self.assertEqual(self.error_code(checked_read, self.asset.pk, number=None, read=fail), "other")
        self.assertEqual(len(calls), 1)


def interleave(read, write, needle):
    selected = Event()

    def writer():
        try:
            if not selected.wait(10):
                raise AssertionError("reader never reached SELECT")
            with connection.cursor() as c:
                c.execute("SET lock_timeout='5s'")
                c.execute("SET statement_timeout='10s'")
            write()
        finally:
            connections.close_all()

    def pause(execute, sql, params, many, context):
        result = execute(sql, params, many, context)
        if not selected.is_set() and needle in sql and sql.lstrip().startswith("SELECT"):
            selected.set()
            future.result(timeout=20)
        return result

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(writer)
        with connection.execute_wrapper(pause):
            result = read()
        if not selected.is_set():
            raise AssertionError("no matching read")
        return result


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrent commits")
class ReadRaces(SimulationFixture, TransactionTestCase):
    def views(self, read, write, needle="maintenance_planreviewround"):
        before = read()
        if self.outer:
            with transaction.atomic():
                during = interleave(read, write, needle)
        else:
            during = interleave(read, write, needle)
        fresh = read()
        self.assertNotEqual(before, fresh)
        self.assertEqual(during, fresh if self.outer else before)

    outer = False

    def test_new_selection(self):
        self.views(lambda: service.prepare_plan_review(self.asset.pk),
                   lambda: self.save(self.choice, expected_number=1), "maintenance_assetplanversion")

    def test_submit(self):
        self.ready()
        read = lambda: service.prepare_plan_review(self.asset.pk)
        p = read()
        self.views(read, lambda: service.submit_plan_review(self.asset.pk, actor=self.actor, expected=p.expected))

    def test_decision(self):
        self.ready()
        self.seed_round()
        pk = self.asset.pk
        key = service.prepare_plan_review(pk).latest_key
        self.views(lambda: service.plan_review_history(pk),
                   lambda: service.decide_plan_review(pk, key=key, actor=self.peer, action="checked"))

    def test_removed_template(self):
        self.ready()
        self.seed_round("checked")
        self.save(self.extra, expected_number=2, expected_round=1)
        self.views(lambda: service.read_plan_review(self.asset.pk, number=1), self.replace_template,
                   "maintenance_templatereview")

    def test_rename(self):
        def rename():
            self.asset.asset_code = "新号"
            self.asset.save()

        self.views(lambda: service.prepare_plan_review(self.asset.pk), rename, "assets_asset")


class OuterReadRaces(ReadRaces):
    outer = True
