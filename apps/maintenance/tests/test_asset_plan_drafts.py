from dataclasses import FrozenInstanceError, replace
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.utils import timezone

from apps.maintenance.asset_plan_drafts import save_asset_plan_draft
from apps.maintenance.asset_plan_selection import TemplateChoice
from apps.maintenance.models import AssetPlan, AssetPlanVersion, AssetTask, CatalogDecision, PlanItem
from apps.maintenance.tests.test_asset_plan_selection import SelectionFixture


class PlanSchemaTests(SelectionFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.plan, = AssetPlan._writer.bulk_create([AssetPlan(asset=self.asset)])
        self.fields = dict(plan=self.plan, catalog=self.catalog_a, review=self.first.review,
                           created_by=self.actor, reason="初稿")
        self.version, = AssetPlanVersion._writer.bulk_create([
            AssetPlanVersion(**self.fields, number=1, item_count=1)
        ])
        self.task, self.other = AssetTask._writer.bulk_create([
            AssetTask(asset=self.asset, task_key=key) for key in ("strasse", "001")
        ])
        self.item, = PlanItem._writer.bulk_create([
            PlanItem(version=self.version, task=self.task, template_item=self.first.items.get(position=1), position=1)
        ])

    def test_database_rejects_duplicate_keys_and_zeroes(self):
        daily = self.first.items.get(position=2)
        for invalid in (
            AssetPlan(asset=self.asset),
            AssetPlanVersion(**self.fields, number=1, item_count=1),
            AssetPlanVersion(**self.fields, number=0, item_count=1),
            AssetPlanVersion(**self.fields, number=2, item_count=0),
            AssetTask(asset=self.asset, task_key="strasse"),
            PlanItem(version=self.version, task=self.task, template_item=daily, position=2),
            PlanItem(version=self.version, task=self.other, template_item=daily, position=1),
            PlanItem(version=self.version, task=self.other, template_item=daily, position=0),
        ):
            with self.subTest(row=type(invalid).__name__), self.assertRaises(IntegrityError), transaction.atomic():
                type(invalid)._writer.bulk_create([invalid])

    def test_public_writes_and_deletion_are_blocked(self):
        for obj in (self.plan, self.version, self.task, self.item):
            manager = type(obj).objects
            for write in (obj.save, obj.delete, manager.create, manager.all().delete,
                          lambda: manager.bulk_create([obj]), lambda: manager.update(pk=obj.pk),
                          lambda: manager.update_or_create(pk=obj.pk)):
                with self.subTest(model=type(obj).__name__), self.assertRaises(ValidationError):
                    write()
        with self.assertRaises(ProtectedError):
            self.asset.delete()
        with self.assertRaises(ProtectedError):
            type(self.item.template_item)._writer.filter(pk=self.item.template_item_id).delete()


class PlanFixture(SelectionFixture):
    def save(self, *choices, **kwargs):
        options = dict(asset_id=self.asset.pk, catalog_id=self.catalog_a.pk, expected_number=0,
                       templates=choices, actor=self.actor, reason=" 现场核对 ")
        return save_asset_plan_draft(**(options | kwargs))

    def counts(self):
        return tuple(model.objects.count() for model in (AssetPlan, AssetPlanVersion, AssetTask, PlanItem))

    def rejected(self, code, *choices, **kwargs):
        before = self.counts()
        with self.assertRaises(ValidationError) as caught:
            self.save(*choices, **kwargs)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(self.counts(), before)
        return caught.exception


class FirstSaveTests(PlanFixture, TestCase):
    def test_order_and_pinned_references(self):
        comparison = self.publish(self.draft)
        other = self.catalog_a.items.get(task_id="M-1").pk
        extra = replace(self.draft.items[1], catalog_item_id=other)
        secondary = self.publish(replace(self.draft, items=(extra,)), other)
        both = replace(self.choice, item_ids=[self.daily, self.weekly])
        result = self.save(templates=[secondary, comparison, both])
        self.assertEqual(self.counts(), (1, 1, 3, 3))
        self.assertEqual(result.asset.id, self.asset.pk)
        summary = result.summary
        self.assertEqual((summary.number, summary.catalog_id, summary.round_no), (1, self.catalog_a.pk, 1))
        self.assertEqual((summary.item_count, summary.reason, summary.created_by_id), (3, "现场核对", self.actor.pk))
        self.assertTrue(timezone.is_aware(summary.created_at))
        self.assertEqual([i.source.id for i in result.items], [other, self.weekly, self.daily])
        self.assertEqual([w.code for w in result.warnings], ["alternative_identical"] * 2)
        self.assertEqual(list(PlanItem.objects.order_by("position").values_list(
            "position", "template_item__version__template_id", "task__task_key"
        )), [(1, secondary.template_id, "m-1"), (2, self.key, "strasse"), (3, self.key, "001")])
        self.assertEqual(AssetPlanVersion.objects.get().review_id, self.first.review_id)
        with self.assertRaises(FrozenInstanceError):
            result.summary.number = 4

    def test_comparison_warnings_and_operator_only(self):
        key = self.catalog_a.items.get(task_id="O-1").pk
        item = replace(self.draft.items[1], catalog_item_id=key)
        operator = self.publish(replace(self.draft, items=(item,)), key)
        result = self.save(operator, TemplateChoice(uuid4(), 1, ()))
        self.assertEqual([w.code for w in result.warnings], ["template_not_found", "cadence_required"])
        self.assertEqual(self.counts(), (1, 1, 1, 1))
        self.assertEqual(result.items[0].source.item.responsible, "operator")

    def test_invalid_selection_preserves_preview_and_never_writes(self):
        duplicate = self.publish(self.draft, self.weekly)
        changed = replace(self.draft.items[0], acceptance="另一验收要求")
        conflict = self.publish(replace(self.draft, items=(changed,)), self.weekly)
        outside = self.catalog_a.items.get(task_id="M-1").pk
        for choices, code in (
            ((), "empty_selection"),
            ((replace(self.choice, item_ids=()),), "empty_selection"),
            ((TemplateChoice(self.key, 1),), "invalid_selection"),
            ((self.choice, duplicate), "duplicate_task"),
            ((self.choice, conflict), "requirements_conflict"),
            ((replace(self.choice, item_ids=(outside,)),), "unknown_item"),
            ((self.choice, TemplateChoice(uuid4(), 1, (True,))), "invalid_selection"),
        ):
            with self.subTest(code=code):
                exc = self.rejected("plan_selection_invalid", *choices)
                self.assertEqual(exc.preview, self.preview(*choices))
                self.blocked(exc.preview, code)
        CatalogDecision._writer.filter(stage="business").delete()
        self.blocked(self.rejected("plan_selection_invalid", self.choice).preview, "catalog_unapproved")

    def test_wrong_catalog_cannot_supply_rows(self):
        other = self.catalog(("001", "读数"), ("1", "检查"))
        self.approve(other)
        foreign = self.publish(self.content(other), other.items.get(task_id="001").pk)
        self.blocked(self.rejected("plan_selection_invalid", self.choice, foreign).preview, "catalog_mismatch")

    def test_only_saved_actors_valid_numbers_and_nonempty_reasons(self):
        for invalid in (None, True, False, -1, "0", 0.0, 2**31):
            self.rejected("invalid_number", self.choice, expected_number=invalid)
        for reason in (None, 1, "  ", "a\x00b"):
            self.rejected("required", self.choice, reason=reason)
        for key in (None, uuid4(), str(self.asset.pk)):
            self.rejected("asset_not_found", self.choice, asset_id=key)
        stale = type(self.actor).objects.create_user(username="deleted")
        type(self.actor).objects.filter(pk=stale.pk).delete()
        for actor in (stale, type(self.actor)(), None):
            self.rejected("invalid_actor", self.choice, actor=actor)
        self.assertEqual(self.rejected("plan_conflict", self.choice, expected_number=2).current_number, 0)

    def test_item_failure_rolls_back_plan_revision_and_tasks(self):
        with patch.object(PlanItem._writer, "bulk_create", side_effect=IntegrityError("模拟写入中断")):
            with self.assertRaises(IntegrityError):
                self.save(self.choice)
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        self.assertEqual(self.save(self.choice).summary.number, 1)
        self.assertEqual(self.rejected("plan_conflict", self.choice).current_number, 1)
