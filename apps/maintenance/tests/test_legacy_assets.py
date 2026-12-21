from dataclasses import replace
from uuid import uuid4

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.assets.models import Asset
from apps.maintenance.legacy_assets import resolve_assets
from apps.maintenance.legacy_rows import prepare_rows
from apps.maintenance.tests.test_asset_plan_selection import SelectionFixture
from apps.maintenance.tests.test_legacy_rows import ROW


class LegacyAssetTests(TestCase):
    def setUp(self):
        self.a, self.b, *_ = map(SelectionFixture.make_asset, ("A", "B", "001", "1"))

    def resolve(self, *changes):
        rows = tuple(replace(ROW, row_number=i, **change) for i, change in enumerate(changes, 1))
        return resolve_assets(prepare_rows(uuid4(), rows))

    def test_distinct_codes(self):
        first, second, third, last = self.resolve(
            {"asset_code": "001"}, {"asset_code": "1"}, {"asset_code": " a "}, {"asset_id": self.a.pk},
        )
        self.assertEqual([first.asset.asset_code, second.asset.asset_code], ["001", "1"])
        self.assertEqual(third.asset.id, self.a.pk)
        self.assertEqual(third.issues[0].code, "current_code_only")
        self.assertFalse(last.issues)

    def test_guards(self):
        blocked = self.resolve(
            {"asset_code": 1}, {"asset_code": "C", "asset_id": self.a.pk}, {"former_code": True},
            {"asset_id": "bad"}, {"asset_id": self.b.pk}, {"former_code": 0}, {"asset_id": object()},
        )
        self.assertTrue(all(x.asset is None for x in blocked))
        self.assertEqual([x.issues[0].code for x in blocked],
                         ["asset_missing", "asset_unknown", "asset_former"] + ["asset_conflict"] * 4)
        self.assertNotIn(self.a.name, repr(blocked))

    def test_storage_inconsistent(self):
        Asset.objects.filter(pk=self.a.pk).update(asset_code="B2")
        hit, = self.resolve({})
        self.assertEqual((hit.asset, hit.issues[0].code), (None, "asset_inconsistent"))

    def test_late_conflict(self):
        for variant in ({"asset_code": "B"}, {"task_id": "001"}, {"asset_id": self.b.pk}):
            rows = ROW, replace(ROW, asset_id=self.a.pk), replace(ROW, **variant)
            owners = resolve_assets(prepare_rows(uuid4(), rows))
            self.assertEqual([x.asset for x in owners], [None] * 3)
            for owner in owners:
                self.assertIn(("source_conflict", (1, 2, 3)), [(i.code, i.related) for i in owner.issues])

    def test_lookup_once(self):
        for count in (1, 40):
            with CaptureQueriesContext(connection) as queries:
                owners = self.resolve(*([{}] * count))
            self.assertEqual(len(queries), 1)
            self.assertEqual([o.asset.id for o in owners], [self.a.pk] * count)
