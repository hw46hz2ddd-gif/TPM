from hashlib import sha256
from unittest import skipUnless
from unittest.mock import patch
from uuid import UUID

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection
from django.db.models.deletion import ProtectedError
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.maintenance import template_validation
from apps.maintenance.catalog_versions import register_catalog
from apps.maintenance.models import CatalogItem, CatalogVersion
from apps.maintenance.template_validation import ValidationFailure
from apps.maintenance.tests.catalog_fixtures import catalog_bytes, race


class CatalogVersionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="author")
        self.data = catalog_bytes()

    def register(self, data=None):
        return register_catalog(self.data if data is None else data, filename="a.xlsx",
                                source_ref="S1", actor=self.user)

    def test_invalid_catalog_never_queries(self):
        with self.assertNumQueries(0):
            for bad in (catalog_bytes(description="=1"), catalog_bytes(omit_other=True),
                        catalog_bytes(daily_id=" STRASSE "), bytearray(self.data), b"broken"):
                self.assertIsInstance(self.register(bad), ValidationFailure)

    def test_missing_provenance(self):
        for ref, actor in ((" ", self.user), (None, self.user), ("S", get_user_model()(pk=self.user.pk))):
            with self.assertRaises(ValidationError):
                register_catalog(self.data, filename="a.xlsx", source_ref=ref, actor=actor)
        self.assertFalse(CatalogVersion.objects.exists())

    def test_retry_preserves_first_source(self):
        other = get_user_model().objects.create_user(username="other")
        first = self.register()
        retry = register_catalog(self.data, filename="b.xlsx", source_ref="S2", actor=other)
        self.assertIsInstance(first.pk, UUID)
        self.assertEqual((retry.pk, retry.source_ref, retry.created_by_id), (first.pk, "S1", self.user.pk))
        self.assertEqual((first.sha256, first.parser_version), (sha256(self.data).hexdigest(), "checklist-catalog-v1"))
        self.assertTrue(timezone.is_aware(first.created_at))
        self.assertEqual(first.created_at, retry.created_at)
        self.assertEqual(set(first.items.values_list("task_key", flat=True)), {"001", "strasse", "m-1", "o-1"})
        self.assertEqual(first.items.get(task_key="strasse").task_id, "Straße")
        with self.assertRaises(ProtectedError):
            self.user.delete()

    def test_changed_bytes_or_parser(self):
        first = self.register()
        edited = self.register(catalog_bytes(description="复查"))
        with patch.object(template_validation, "PARSER_VERSION", "v2"):
            reparsed = self.register()
        self.assertEqual(len({first.pk, edited.pk, reparsed.pk}), 3)
        self.assertEqual(CatalogItem.objects.count(), 12)

    def test_source_row_roundtrip(self):
        fields = ("sheet_name", "source_row_number", "task_id", "description_cn", "cadence", "responsible")
        source = template_validation.read_catalog(self.data, filename="a.xlsx")
        self.assertCountEqual(self.register().items.values_list(*fields),
                              [tuple(getattr(row, name) for name in fields) for row in source.items])

    def test_existing_catalog_mismatch(self):
        version = self.register()
        # Simulate corrupt persisted data outside the public ORM.
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM maintenance_catalogitem WHERE id = %s", [version.items.first().pk])
        with self.assertRaises(ValidationError) as error:
            self.register()
        self.assertEqual(error.exception.code, "catalog_conflict")
        self.assertEqual(version.items.count(), 3)

    def test_item_failure_rolls_back_version(self):
        with patch("apps.maintenance.catalog_versions._insert_items", side_effect=RuntimeError("insert failed")):
            with self.assertRaisesRegex(RuntimeError, "insert failed"):
                self.register()
        self.assertEqual((CatalogVersion.objects.count(), CatalogItem.objects.count()), (0, 0))

    def test_history_cannot_be_edited_or_extended(self):
        version = self.register()
        item = version.items.first()
        for obj, field in ((version, "source_ref"), (item, "task_id")):
            qs = type(obj).objects.filter(pk=obj.pk)
            for change in (obj.save, obj.delete, qs.delete, lambda: qs.update(**{field: "changed"}),
                           lambda: qs.bulk_update([obj], [field]),
                           lambda: qs.update_or_create(pk=obj.pk, defaults={field: "changed"}),
                           lambda: qs.bulk_create([obj], update_conflicts=True,
                                                  update_fields=[field], unique_fields=["pk"])):
                with self.assertRaises(ValidationError):
                    change()
        item.pk = None
        item.task_id = item.task_key = "extra"
        with self.assertRaises(ValidationError):
            item.save()
        with self.assertRaises(ValidationError):
            version.items.bulk_create([item])
        self.assertEqual(version.items.count(), 4)


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrency")
class ConcurrentRegistrationTests(TransactionTestCase):
    def test_concurrent_registration(self):
        data = catalog_bytes()
        user = get_user_model().objects.create_user(username="author")

        def register():
            return register_catalog(data, filename="a.xlsx", source_ref="S1", actor=user).pk

        first, retry = race(register, register)
        self.assertEqual(first, retry)
        self.assertEqual((CatalogVersion.objects.count(), CatalogItem.objects.count()), (1, 4))
