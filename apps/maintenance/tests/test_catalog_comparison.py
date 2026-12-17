from hashlib import sha256
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from openpyxl import Workbook

from apps.maintenance import template_validation
from apps.maintenance.catalog_comparison import compare_catalog_versions
from apps.maintenance.catalog_versions import register_catalog
from apps.maintenance.checklist_catalog import REQUIRED_HEADERS
from apps.maintenance.models import CatalogItem
from apps.maintenance.template_validation import CatalogIdentity
from apps.maintenance.tests.catalog_fixtures import catalog_bytes


def workbook_bytes(daily, *, weekly_id="Straße", monthly=()):
    workbook = Workbook(write_only=True)
    for name, rows in (
        ("Daily", daily),
        ("Weekly", [(weekly_id, "紧固", "Maintenance")]),
        ("Monthly", [("M-1", "润滑", "Maintenance"), *monthly]),
        ("Other", [("O-1", "观察", "Operator")]),
    ):
        sheet = workbook.create_sheet(f"Checklist - {name}")
        sheet.append(REQUIRED_HEADERS)
        for row in rows:
            sheet.append(row)
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()


class CatalogComparisonTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.author = get_user_model().objects.create_user(username="catalog-author")

    def register(self, data):
        return register_catalog(data, filename="test.xlsx", source_ref="synthetic", actor=self.author)

    def test_all_changes_are_traceable(self):
        old = self.register(workbook_bytes([("M1", "清洁滤网", "Operator"), ("001", "检查油压", "Operator")]))
        new = self.register(workbook_bytes(
            [("1", "检查油压", "Operator")], weekly_id="STRASSE", monthly=[("M1", "更换滤网", "Maintenance")]
        ))
        report = compare_catalog_versions(old.pk, new.pk)
        self.assertEqual([r.task_id for r in report.removed], ["001"])
        self.assertEqual([r.task_id for r in report.added], ["1"])
        self.assertEqual(report.unchanged_count, 3)
        change, = report.changed
        self.assertEqual(change.fields, ("description_cn", "responsible", "cadence"))
        self.assertTrue(change.description_changed)
        self.assertEqual((change.before.sheet_name, change.before.source_row_number), ("Checklist - Daily", 2))
        self.assertEqual((change.after.sheet_name, change.after.source_row_number), ("Checklist - Monthly", 3))
        self.assertEqual((change.before.description_cn, change.after.description_cn), ("清洁滤网", "更换滤网"))
        self.assertEqual((change.before.responsible, change.after.responsible), ("operator", "maintenance"))
        self.assertEqual((change.before.cadence, change.after.cadence), ("daily", "monthly"))

    def test_display_or_position_only(self):
        rows = [("M2", "检查", "Operator"), ("M1", "观察", "Maintenance")]
        old = self.register(workbook_bytes(rows))
        new = self.register(workbook_bytes(list(reversed(rows)), weekly_id="STRASSE"))
        report = compare_catalog_versions(old.pk, new.pk)
        self.assertEqual((report.added, report.removed, report.changed, report.unchanged_count), ((), (), (), 5))

    def test_change_order_and_independent_fields(self):
        old = self.register(workbook_bytes([("Z", "观察", "Operator"), ("a", "紧固", "Maintenance")]))
        new = self.register(workbook_bytes([("z", "巡查", "Operator"), ("A", "紧固", "Operator")]))
        report = compare_catalog_versions(old.pk, new.pk)
        self.assertEqual(
            [(r.before.task_id, r.after.task_id, r.fields, r.description_changed) for r in report.changed],
            [("a", "A", ("responsible",), False), ("Z", "z", ("description_cn",), True)],
        )

    def test_direction_identity_and_stability(self):
        data = catalog_bytes()
        old = self.register(data)
        new = self.register(catalog_bytes(daily_id="D2"))
        forward = compare_catalog_versions(old.pk, new.pk)
        self.assertEqual(forward, compare_catalog_versions(old.pk, new.pk))
        reverse = compare_catalog_versions(new.pk, old.pk)
        self.assertEqual((reverse.added, reverse.removed), (forward.removed, forward.added))
        same = compare_catalog_versions(old.pk, old.pk)
        self.assertEqual((same.added, same.removed, same.changed, same.unchanged_count), ((), (), (), 4))
        with patch.object(template_validation, "PARSER_VERSION", "synthetic-v2"):
            revised = self.register(data)
        report = compare_catalog_versions(old.pk, revised.pk)
        self.assertEqual((report.before.id, report.after.id), (old.pk, revised.pk))
        self.assertEqual(report.before.identity, CatalogIdentity(sha256(data).hexdigest(), old.parser_version))
        self.assertEqual(report.after.identity, CatalogIdentity(sha256(data).hexdigest(), "synthetic-v2"))
        self.assertEqual(report.unchanged_count, 4)

    def test_missing_or_inconsistent(self):
        old = self.register(catalog_bytes())
        for ids in ((old.pk, uuid4()), (uuid4(), old.pk)):
            with self.assertRaises(ValidationError) as error:
                compare_catalog_versions(*ids)
            self.assertEqual(error.exception.code, "catalog_not_found")

        # Simulate damaged persisted snapshots in this rollback-only test.
        for number, changes in enumerate((None, {"task_key": "bad"}, {"description_cn": "  "},
                                          {"sheet_name": "Checklist - Monthly"})):
            with self.subTest(changes=changes):
                new = self.register(catalog_bytes(daily_id=f"candidate-{number}"))
                rows = CatalogItem._writer.filter(version=new, cadence="daily")
                if changes is None:
                    rows.delete()
                else:
                    rows.update(**changes)
                with self.assertRaises(ValidationError) as error:
                    compare_catalog_versions(old.pk, new.pk)
                self.assertEqual(error.exception.code, "catalog_inconsistent")
