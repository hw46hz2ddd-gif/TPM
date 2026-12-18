from dataclasses import replace

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from apps.maintenance.models import ApplicabilityItem, ApplicabilityReview, AssetPlanVersion, PlanItem
from apps.maintenance.tests.test_asset_plan_drafts import PlanFixture


class ApplicabilityFixture(PlanFixture):
    def setUp(self):
        super().setUp()
        self.both = replace(self.choice, item_ids=(self.weekly, self.daily))
        self.save(self.both)
        self.version = AssetPlanVersion.objects.get()
        self.row, self.operator = self.version.items.order_by("position")
        self.m, self.o = self.row.pk, self.operator.pk
        self.peer = type(self.actor).objects.create_user(username="applicability-peer")


class ApplicabilitySchemaTests(ApplicabilityFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.fields = dict(version=self.version, actor=self.actor, reason="初次核对")
        self.header, = ApplicabilityReview._writer.bulk_create([
            ApplicabilityReview(**self.fields, number=1, item_count=2)
        ])
        self.item, = ApplicabilityItem._writer.bulk_create([
            ApplicabilityItem(review=self.header, plan_item=self.row, status="applicable",
                              note="手册", origin=self.header)
        ])

    def test_schema_rejects_duplicates_zeroes_and_invalid_states(self):
        for invalid in (
            ApplicabilityReview(**self.fields, number=1, item_count=2),
            ApplicabilityReview(**self.fields, number=0, item_count=2),
            ApplicabilityReview(**self.fields, number=2, item_count=0),
            ApplicabilityItem(review=self.header, plan_item=self.row, status="pending"),
            ApplicabilityItem(review=self.header, plan_item=self.operator, status="unknown"),
        ):
            with self.subTest(obj=invalid), self.assertRaises(IntegrityError), transaction.atomic():
                type(invalid)._writer.bulk_create([invalid])

    def test_history_is_protected(self):
        for obj in (self.header, self.item):
            manager = type(obj).objects
            for action in (obj.save, obj.delete, manager.create, manager.all().delete,
                           lambda: manager.bulk_create([obj]), lambda: manager.update(pk=obj.pk),
                           lambda: manager.update_or_create(pk=obj.pk)):
                with self.subTest(model=type(obj).__name__), self.assertRaises(ValidationError):
                    action()
        with self.assertRaises(ProtectedError):
            PlanItem._writer.filter(pk=self.row.pk).delete()
        with self.assertRaises(ProtectedError):
            ApplicabilityReview._writer.filter(pk=self.header.pk).delete()
