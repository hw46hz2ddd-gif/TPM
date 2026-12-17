from django.db import IntegrityError, transaction
from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.assets import models as asset_models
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
    def test_asset_extended_fields_default_to_unrecorded_values(self):
        field_names = {field.name for field in Asset._meta.get_fields()}
        self.assertTrue(
            {"parent", "serial_number", "criticality", "commissioning_value", "description", "model_mark"}
            <= field_names
        )

        asset = Asset.objects.create(**asset_values())

        self.assertIsNone(asset.parent)
        self.assertEqual(asset.serial_number, "")
        self.assertEqual(asset.criticality, "")
        self.assertEqual(asset.commissioning_value, "")
        self.assertEqual(asset.description, "")
        self.assertEqual(asset.model_mark, "")
        self.assertEqual(asset.commissioning_year, 2024)

    def test_serial_number_is_optional_and_not_unique(self):
        self.assertIn("serial_number", {field.name for field in Asset._meta.get_fields()})

        blank = Asset.objects.create(**asset_values(asset_code="Blank", serial_number=""))
        first = Asset.objects.create(**asset_values(asset_code="First", serial_number="SN-1"))
        duplicate = Asset.objects.create(**asset_values(asset_code="Duplicate", serial_number="SN-1"))
        case_variant = Asset.objects.create(**asset_values(asset_code="Case", serial_number="sn-1"))

        self.assertEqual(blank.serial_number, "")
        self.assertEqual(
            [first.serial_number, duplicate.serial_number, case_variant.serial_number],
            ["SN-1", "SN-1", "sn-1"],
        )

    def test_model_mark_is_independent_from_model(self):
        self.assertIn("model_mark", {field.name for field in Asset._meta.get_fields()})

        asset = Asset.objects.create(
            **asset_values(model="MODEL-1", model_mark="MARK-2")
        )

        self.assertEqual(asset.model, "MODEL-1")
        self.assertEqual(asset.model_mark, "MARK-2")

    def test_criticality_choices_and_field_metadata(self):
        self.assertTrue(hasattr(Asset, "Criticality"))

        field = Asset._meta.get_field("criticality")
        self.assertEqual(
            list(field.choices),
            [("", "未记录"), ("A", "A"), ("B", "B"), ("C", "C")],
        )
        self.assertTrue(field.blank)
        self.assertEqual(field.default, "")

    def test_asset_approval_snapshot_has_one_to_one_protected_shape(self):
        self.assertTrue(hasattr(asset_models, "AssetApprovalSnapshot"))

        snapshot_model = asset_models.AssetApprovalSnapshot
        asset_field = snapshot_model._meta.get_field("asset")
        self.assertTrue(asset_field.one_to_one)
        self.assertTrue(asset_field.primary_key)
        self.assertEqual(asset_field.remote_field.related_name, "approval_snapshot")
        self.assertIs(asset_field.remote_field.on_delete, asset_models.models.PROTECT)
        self.assertEqual(
            {field.name for field in snapshot_model._meta.fields},
            {
                "asset",
                "import_run",
                "schema_version",
                "pristine_sha256",
                "reviewed_sha256",
                "review_row_number",
                "source_row_numbers",
                "was_duplicate",
                "approved_values",
                "review_note",
                "created_at",
            },
        )

    def test_database_rejects_invalid_criticality(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Asset.objects.create(
                    **asset_values(asset_code="Invalid-Criticality", criticality="D")
                )

    def test_database_accepts_unrecorded_and_abc_criticality(self):
        for index, criticality in enumerate(("", "A", "B", "C"), start=1):
            asset = Asset.objects.create(
                **asset_values(
                    asset_code=f"Criticality-{index}",
                    criticality=criticality,
                )
            )
            self.assertEqual(asset.criticality, criticality)

    def test_database_rejects_direct_self_parent(self):
        asset = Asset(**asset_values(asset_code="Self-Parent"))
        asset.parent = asset

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                asset.save()

    def test_database_accepts_normal_parent(self):
        parent = Asset.objects.create(**asset_values(asset_code="Parent"))
        child = Asset.objects.create(
            **asset_values(asset_code="Child", parent=parent)
        )

        self.assertEqual(child.parent, parent)

    def test_asset_full_clean_accepts_blank_parent_and_acyclic_chain(self):
        root = Asset.objects.create(**asset_values(asset_code="Root"))
        child = Asset.objects.create(
            **asset_values(asset_code="Chain-Child", parent=root)
        )
        grandchild = Asset(
            **asset_values(asset_code="Grandchild", parent=child)
        )

        root.full_clean()
        child.full_clean()
        grandchild.full_clean()

    def test_asset_full_clean_rejects_direct_parent_reference(self):
        asset = Asset.objects.create(**asset_values(asset_code="Direct-Cycle"))
        asset.parent = asset

        with self.assertRaisesMessage(ValidationError, "父资产"):
            asset.full_clean()

    def test_asset_full_clean_rejects_indirect_parent_cycle(self):
        first = Asset.objects.create(**asset_values(asset_code="Cycle-A"))
        second = Asset.objects.create(**asset_values(asset_code="Cycle-B"))
        third = Asset.objects.create(**asset_values(asset_code="Cycle-C"))
        first.parent = second
        first.save(update_fields={"parent"})
        second.parent = third
        second.save(update_fields={"parent"})
        third.parent = first

        with self.assertRaises(ValidationError) as caught:
            third.full_clean()

        message = str(caught.exception)
        for asset_code in ("Cycle-A", "Cycle-B", "Cycle-C"):
            self.assertIn(asset_code, message)

    def test_parent_validation_terminates_when_legacy_cycle_already_exists(self):
        first = Asset.objects.create(**asset_values(asset_code="Legacy-Cycle-A"))
        second = Asset.objects.create(**asset_values(asset_code="Legacy-Cycle-B"))
        Asset.objects.filter(pk=first.pk).update(parent_id=second.pk)
        Asset.objects.filter(pk=second.pk).update(parent_id=first.pk)
        first.refresh_from_db()

        with self.assertRaises(ValidationError) as caught:
            first.full_clean()

        message = str(caught.exception)
        self.assertIn("Legacy-Cycle-A", message)
        self.assertIn("Legacy-Cycle-B", message)

    def test_database_rejects_snapshot_schema_version_other_than_one(self):
        asset = Asset.objects.create(**asset_values(asset_code="Schema-Version"))

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                asset_models.AssetApprovalSnapshot.objects.bulk_create(
                    [
                        asset_models.AssetApprovalSnapshot(
                            asset=asset,
                            schema_version=2,
                            pristine_sha256="a" * 64,
                            reviewed_sha256="b" * 64,
                            review_row_number=2,
                            source_row_numbers=[2],
                            was_duplicate=False,
                            approved_values={},
                        )
                    ]
                )

    def test_database_rejects_snapshot_review_row_zero(self):
        asset = Asset.objects.create(**asset_values(asset_code="Review-Row"))

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                asset_models.AssetApprovalSnapshot.objects.bulk_create(
                    [
                        asset_models.AssetApprovalSnapshot(
                            asset=asset,
                            schema_version=1,
                            pristine_sha256="a" * 64,
                            reviewed_sha256="b" * 64,
                            review_row_number=0,
                            source_row_numbers=[2],
                            was_duplicate=False,
                            approved_values={},
                        )
                    ]
                )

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
