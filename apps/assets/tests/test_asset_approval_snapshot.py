from copy import deepcopy

from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models.signals import pre_save
from django.db.models.deletion import ProtectedError
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.assets.models import Asset, AssetApprovalSnapshot
from apps.assets.services.asset_approval_evidence import (
    APPROVAL_HEADERS_V1,
    serialize_approved_values,
)


def create_asset(asset_code="Pump-A"):
    return Asset.objects.create(
        asset_code=asset_code,
        name="Cooling pump",
        model="CP-100",
        location="Room 1",
        commissioning_year=2024,
        owner_name="Li Wei",
    )


class AssetApprovalSnapshotValidationTests(TestCase):
    def setUp(self):
        self.asset = create_asset()
        values = [None] * len(APPROVAL_HEADERS_V1)
        values[0] = " Pump-A "
        values[14] = "  Reviewed note  "
        self.payload = serialize_approved_values(tuple(values))

    def snapshot(self, **overrides):
        values = {
            "asset": self.asset,
            "schema_version": 1,
            "pristine_sha256": "a" * 64,
            "reviewed_sha256": "b" * 64,
            "review_row_number": 2,
            "source_row_numbers": [2, 3],
            "was_duplicate": True,
            "approved_values": deepcopy(self.payload),
            "review_note": "Reviewed note",
        }
        values.update(overrides)
        return AssetApprovalSnapshot(**values)

    def test_valid_snapshot_full_clean_and_initial_save(self):
        snapshot = self.snapshot()

        snapshot.full_clean()
        snapshot.save()

        saved = AssetApprovalSnapshot.objects.get(asset=self.asset)
        self.assertEqual(saved.source_row_numbers, [2, 3])
        self.assertEqual(saved.review_note, "Reviewed note")

    def test_rejects_invalid_hashes(self):
        for field_name in ("pristine_sha256", "reviewed_sha256"):
            for value in ("A" * 64, "a" * 63, "g" * 64):
                with self.subTest(field=field_name, value=value):
                    snapshot = self.snapshot(**{field_name: value})
                    with self.assertRaises(ValidationError):
                        snapshot.full_clean()

    def test_rejects_invalid_source_row_sequences(self):
        invalid_values = (
            [],
            [2, 2],
            [3, 2],
            [0],
            [-1],
            [True],
            ["2"],
        )
        for value in invalid_values:
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    self.snapshot(source_row_numbers=value).full_clean()

    def test_rejects_wrong_schema_headers_tags_and_lengths(self):
        wrong_header = deepcopy(self.payload)
        wrong_header["headers"][0] = "changed"
        wrong_tag = deepcopy(self.payload)
        wrong_tag["values"][0] = {"type": "unknown", "value": None}
        wrong_length = deepcopy(self.payload)
        wrong_length["values"].pop()

        cases = (
            self.snapshot(schema_version=2),
            self.snapshot(approved_values=wrong_header),
            self.snapshot(approved_values=wrong_tag),
            self.snapshot(approved_values=wrong_length),
        )
        for snapshot in cases:
            with self.subTest(snapshot=snapshot):
                with self.assertRaises(ValidationError):
                    snapshot.full_clean()

    def test_rejects_non_integer_schema_and_review_row_metadata_before_coercion(self):
        for field_name, value in (
            ("schema_version", 1.7),
            ("schema_version", True),
            ("review_row_number", 4.9),
            ("review_row_number", True),
        ):
            with self.subTest(field=field_name, value=value):
                with self.assertRaises(ValidationError):
                    self.snapshot(**{field_name: value}).full_clean()

    def test_rejects_review_note_mismatch_after_trimmed_text_normalization(self):
        with self.assertRaises(ValidationError):
            self.snapshot(review_note="Different note").full_clean()

    def test_rejects_approved_asset_id_mismatch_after_normalization(self):
        payload = deepcopy(self.payload)
        payload["values"][0] = {"type": "string", "value": "Pump-B"}

        with self.assertRaises(ValidationError):
            self.snapshot(approved_values=payload).full_clean()

    def test_numeric_approved_text_matches_preflight_normalization(self):
        asset = create_asset("123")
        values = [None] * len(APPROVAL_HEADERS_V1)
        values[0] = 123
        values[14] = 456
        payload = serialize_approved_values(tuple(values))

        self.snapshot(
            asset=asset,
            approved_values=payload,
            review_note="456",
        ).full_clean()

    def test_initial_save_rejects_duplicate_one_to_one_snapshot(self):
        self.snapshot().save()

        with self.assertRaises(ValidationError):
            self.snapshot().save()

    def test_snapshot_protects_approved_asset_from_deletion(self):
        self.snapshot().save()

        with self.assertRaises(ProtectedError):
            self.asset.delete()


class AssetApprovalSnapshotImmutabilityTests(TransactionTestCase):
    def setUp(self):
        self.asset = create_asset("Immutable-Pump")
        values = [None] * len(APPROVAL_HEADERS_V1)
        values[0] = self.asset.asset_code
        values[14] = "Original note"
        self.payload = serialize_approved_values(tuple(values))

    def build_snapshot(self, asset=None):
        target = asset or self.asset
        payload = deepcopy(self.payload)
        payload["values"][0] = {"type": "string", "value": target.asset_code}
        return AssetApprovalSnapshot(
            asset=target,
            schema_version=1,
            pristine_sha256="a" * 64,
            reviewed_sha256="b" * 64,
            review_row_number=2,
            source_row_numbers=[2],
            was_duplicate=False,
            approved_values=payload,
            review_note="Original note",
        )

    def create_snapshot(self, asset=None):
        snapshot = self.build_snapshot(asset)
        snapshot.save()
        return snapshot

    def test_snapshot_instance_update_is_rejected_and_preserves_row(self):
        snapshot = self.create_snapshot()
        original_payload = deepcopy(snapshot.approved_values)
        snapshot.approved_values["values"][14] = {
            "type": "string",
            "value": "Changed note",
        }
        snapshot.review_note = "Changed note"

        with self.assertRaises(ValidationError):
            snapshot.save(update_fields={"approved_values", "review_note"})

        snapshot.refresh_from_db()
        self.assertEqual(snapshot.approved_values, original_payload)
        self.assertEqual(snapshot.review_note, "Original note")

    def test_snapshot_instance_delete_is_rejected_and_preserves_row(self):
        snapshot = self.create_snapshot()

        with self.assertRaises(ValidationError):
            snapshot.delete()

        self.assertTrue(
            AssetApprovalSnapshot.objects.filter(pk=snapshot.pk).exists()
        )

    def test_snapshot_queryset_and_bulk_mutation_paths_are_rejected(self):
        snapshot = self.create_snapshot()

        with self.assertRaises(ValidationError):
            AssetApprovalSnapshot.objects.filter(pk=snapshot.pk).update(
                review_note="Changed note"
            )
        with self.assertRaises(ValidationError):
            AssetApprovalSnapshot.objects.filter(pk=snapshot.pk).delete()

        snapshot.review_note = "Changed note"
        with self.assertRaises(ValidationError):
            AssetApprovalSnapshot.objects.bulk_update([snapshot], ["review_note"])
        with self.assertRaises(ValidationError):
            AssetApprovalSnapshot.objects.update_or_create(
                asset=self.asset,
                defaults={"review_note": "Changed note"},
            )

        conflict_asset = create_asset("Conflict-Pump")
        conflict_snapshot = self.build_snapshot(conflict_asset)
        with self.assertRaises(ValidationError):
            AssetApprovalSnapshot.objects.bulk_create(
                [conflict_snapshot], ignore_conflicts=True
            )
        with self.assertRaises(ValidationError):
            AssetApprovalSnapshot.objects.bulk_create(
                [self.build_snapshot(self.asset)],
                update_conflicts=True,
                update_fields=["review_note"],
                unique_fields=["asset"],
            )

        existing, created = AssetApprovalSnapshot.objects.get_or_create(
            asset=self.asset,
            defaults={"review_note": "Changed note"},
        )
        self.assertFalse(created)
        self.assertEqual(existing.pk, snapshot.pk)

        bulk_asset = create_asset("Bulk-Pump")
        AssetApprovalSnapshot.objects.bulk_create(
            [self.build_snapshot(bulk_asset)]
        )
        self.assertTrue(
            AssetApprovalSnapshot.objects.filter(pk=bulk_asset.pk).exists()
        )

    def test_snapshot_base_manager_mutation_paths_are_rejected(self):
        snapshot = self.create_snapshot()
        base_manager = AssetApprovalSnapshot._base_manager

        with self.assertRaises(ValidationError):
            base_manager.filter(pk=snapshot.pk).update(review_note="Changed")
        with self.assertRaises(ValidationError):
            base_manager.filter(pk=snapshot.pk).delete()
        with self.assertRaises(ValidationError):
            base_manager.bulk_create(
                [self.build_snapshot(self.asset)],
                update_conflicts=True,
                update_fields=["review_note"],
                unique_fields=["asset"],
            )

    def test_racing_initial_save_cannot_overwrite_competing_snapshot(self):
        candidate = self.build_snapshot()
        candidate.created_at = timezone.now()
        competitor = self.build_snapshot()
        competitor.review_note = "Competing note"
        competitor.approved_values["values"][14] = {
            "type": "string",
            "value": "Competing note",
        }

        def insert_competitor(sender, instance, **kwargs):
            if instance is candidate:
                AssetApprovalSnapshot.objects.bulk_create([competitor])

        pre_save.connect(
            insert_competitor,
            sender=AssetApprovalSnapshot,
            dispatch_uid="snapshot-race-regression",
        )
        try:
            with self.assertRaises(IntegrityError):
                candidate.save()
        finally:
            pre_save.disconnect(
                sender=AssetApprovalSnapshot,
                dispatch_uid="snapshot-race-regression",
            )

        saved = AssetApprovalSnapshot.objects.get(pk=self.asset.pk)
        self.assertEqual(saved.review_note, "Competing note")
        self.assertEqual(saved.approved_values, competitor.approved_values)
        self.assertEqual(saved.pristine_sha256, competitor.pristine_sha256)

    def test_initial_save_rejects_update_options(self):
        for kwargs in (
            {"force_update": True},
            {"update_fields": {"review_note"}},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValidationError):
                    self.build_snapshot().save(**kwargs)
