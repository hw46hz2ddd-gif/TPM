from django.db import IntegrityError, transaction
from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.assets.models import Asset, normalize_asset_code


def asset_values(**overrides):
    values = {
        "asset_code": "Pump-A",
        "name": "Cooling pump",
        "model": "CP-100",
        "location": "Room 1",
        "commissioning_year": 2024,
        "owner_name": "Li Wei",
    }
    values.update(overrides)
    return values


class NormalizeAssetCodeTests(TestCase):
    def test_normalize_asset_code_strips_whitespace_and_casefolds_unicode(self):
        self.assertEqual(normalize_asset_code("  Straße-1  "), "strasse-1")


class AssetModelTests(TestCase):
    def test_asset_has_stable_uuid_and_timestamps(self):
        asset = Asset.objects.create(**asset_values())
        original_id = asset.pk

        self.assertIsNotNone(asset.created_at)
        self.assertIsNotNone(asset.updated_at)

        asset.asset_code = "Pump-B"
        asset.save()
        asset.refresh_from_db()

        self.assertEqual(asset.pk, original_id)

    def test_asset_code_is_trimmed_and_normalized(self):
        asset = Asset.objects.create(**asset_values(asset_code=" Pump-A  "))

        self.assertEqual(asset.asset_code, "Pump-A")
        self.assertEqual(asset.asset_code_key, "pump-a")

    def test_partial_save_does_not_restore_stale_asset_code(self):
        asset = Asset.objects.create(**asset_values())
        stale_instance = Asset.objects.get(pk=asset.pk)

        asset.asset_code = "Pump-B"
        asset.save(update_fields={"asset_code"})
        stale_instance.location = "Room 2"
        stale_instance.save(update_fields={"location"})

        asset.refresh_from_db()
        self.assertEqual(asset.asset_code, "Pump-B")
        self.assertEqual(asset.asset_code_key, "pump-b")
        self.assertEqual(asset.location, "Room 2")

    def test_casefolded_asset_code_is_unique(self):
        Asset.objects.create(**asset_values(asset_code="Straße-1"))

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Asset.objects.create(**asset_values(asset_code="STRASSE-1"))

    def test_optional_asset_fields_default_blank(self):
        asset = Asset(**asset_values())

        self.assertEqual(asset.production_line, "")
        self.assertEqual(asset.process, "")
        self.assertEqual(asset.manufacturer, "")
        self.assertTrue(Asset._meta.get_field("production_line").blank)
        self.assertTrue(Asset._meta.get_field("process").blank)
        self.assertTrue(Asset._meta.get_field("manufacturer").blank)

    def test_commissioning_year_must_be_positive(self):
        asset = Asset(**asset_values(commissioning_year=0))

        with self.assertRaises(ValidationError):
            asset.full_clean()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Asset.objects.create(**asset_values(commissioning_year=0))
