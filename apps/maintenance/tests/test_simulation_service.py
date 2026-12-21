from dataclasses import replace
from io import BytesIO

from django.db import connection, transaction
from django.test import TestCase, TransactionTestCase
from openpyxl import load_workbook

from apps.maintenance import asset_plan_simulation as service
from apps.maintenance.asset_plan_triggers import TriggerChange as C
from apps.maintenance.catalog_versions import register_catalog
from apps.maintenance.models import AssetPlanVersion
from apps.maintenance.tests.simulation_fixtures import SHIFT, SimulationFixture
from apps.maintenance.tests.test_catalog_comparison import workbook_bytes
from apps.maintenance.tests.test_trigger_rules import TIME
from apps.workorders.models import WorkOrder


class ExampleTests(SimulationFixture, TestCase):
    def catalog(self, *rows):
        monthly = [("M01", "润滑", "Maintenance")]
        data = workbook_bytes([(k, v, "Operator") for k, v in rows], monthly=monthly)
        book = load_workbook(BytesIO(data))
        book["Checklist - Other"].append(("O01", "观察", "Operator"))
        stream = BytesIO()
        book.save(stream)
        return register_catalog(stream.getvalue(), filename="synthetic.xlsx", source_ref="test", actor=self.actor)

    def test_example(self):
        pk = self.asset.pk
        self.asset.asset_code = "P-100"
        self.asset.save()
        self.save(self.choice, expected_number=1)
        ids = [self.catalog_a.items.get(task_id=key).pk for key in ("M01", "O01")]
        sources = tuple(replace(i, catalog_item_id=n) for i, n in zip(self.draft.items, ids, strict=True))
        self.save(self.publish(replace(self.draft, items=sources), *ids), expected_number=2)
        self.version = AssetPlanVersion.objects.get(number=3)
        self.m, self.o = self.version.items.order_by("position").values_list("pk", flat=True)
        for n in range(5):
            self.applicable(self.m, self.o, expected=n)
        for n in range(2):
            self.maintain(C(self.m, "save", dict(TIME, basis=f"维护{n}")), number=n, review=5)
        for n in range(4):
            self.inspect_save(C(self.o, "save", dict(SHIFT, basis=f"点检{n}")), number=n, review=5)
        p = service.prepare_plan_review(pk)
        submitted = service.submit_plan_review(pk, actor=self.actor, expected=p.expected)
        returned = service.decide_plan_review(pk, key=submitted.key, action="returned", actor=self.peer,
                                              note="请订正 O01 的班次依据")
        self.inspect_save(C(self.o, "save", dict(SHIFT, basis="点检3", shift_basis="班末")),
                          number=4, review=5, expected_round=1)
        next_round = service.submit_plan_review(pk, actor=self.actor, expected=service.prepare_plan_review(pk).expected)
        done = service.decide_plan_review(pk, key=next_round.key, action="checked", actor=self.peer)
        history = service.plan_review_history(pk)
        second, first = history.entries
        detail = service.read_plan_review(pk, number=1)
        self.assertEqual((first.draft_number, first.review_number, first.config_number, first.exemption_number,
                          first.inspection_number, second.inspection_number, second.external_count), (3, 5, 2, 0, 4, 5, 4))
        self.assertEqual((first.state, second.state), ("returned", "checked"))
        self.assertEqual(dict(detail.snapshot.rows[1].config.values)["shift_basis"], "交接前")
        self.assertEqual((detail.current.inspection_number, detail.current.source_state), (5, "已核实"))
        self.assertFalse(WorkOrder.objects.exists())
        for result in (p, submitted, returned, done, history, detail):
            self.assertEqual(result.scope, "仅模拟核对，未批准、未生效、不可派工")
            self.assertFalse(hasattr(result, "approved") or hasattr(result, "executable"))


class ManualTests(SimulationFixture, TransactionTestCase):
    def test_manual_sqlite_and_caller_state(self):
        self.ready()
        active = []

        def observe(execute, sql, params, many, context):
            if connection.vendor == "sqlite" and sql.strip().upper().startswith("SELECT "):
                active.append(connection.connection.in_transaction)
            return execute(sql, params, many, context)

        def level():
            with connection.cursor() as cursor:
                cursor.execute("SHOW transaction_isolation" if connection.vendor == "postgresql"
                               else "PRAGMA read_uncommitted")
                return cursor.fetchone()[0]

        original, mode = self.asset.name, level()
        connection.set_autocommit(False)
        try:
            with connection.execute_wrapper(observe):
                service.prepare_plan_review(self.asset.pk)
            if connection.vendor == "sqlite":
                self.assertTrue(active and all(active))
            self.asset.name = "临时值"
            self.asset.save()
            with transaction.atomic():
                p = service.prepare_plan_review(self.asset.pk)
                self.assertEqual(p.report.asset.name, "临时值")
            self.assertEqual((connection.get_autocommit(), level()), (False, mode))
        finally:
            connection.rollback()
            connection.set_autocommit(True)
        self.asset.refresh_from_db()
        self.assertEqual(self.asset.name, original)
