from dataclasses import FrozenInstanceError, replace
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.maintenance.asset_plan_drafts import save_asset_plan_draft
from apps.maintenance.asset_plan_history import asset_plan_history, read_asset_plan_draft
from apps.maintenance.asset_plan_selection import TemplateChoice
from apps.maintenance.models import (
    AssetPlan, AssetPlanVersion, AssetTask, CatalogDecision, PlanItem, TemplateDecision, TemplateReview,
)
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.template_versions import revise_template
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

    def test_cannot_save_before_approval_time(self):
        TemplateDecision._writer.filter(review__template_id=self.key).update(
            decided_at=timezone.now() + timedelta(days=1)
        )
        self.rejected("plan_source_invalid", self.choice)
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        # A coarse clock may record approval and save at the same instant.
        instant = timezone.now()
        TemplateDecision._writer.filter(review__template_id=self.key).update(decided_at=instant)
        with patch.object(timezone, "now", return_value=instant):
            self.save(self.choice)
            copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
            self.submit(2)
            self.resolve(2)
        self.assertEqual(read_asset_plan_draft(self.asset.pk).templates, (self.choice,))


class PlanRevisionTests(PlanFixture, TestCase):
    def test_only_selected_templates_reopen_with_pinned_alternatives(self):
        comparison = self.publish(self.draft)
        other = self.publish(self.draft, self.daily)
        result = self.save(self.choice, comparison, other)
        draft = read_asset_plan_draft(self.asset.pk)
        self.assertEqual(draft.summary, result.summary)
        self.assertEqual(draft.templates, (self.choice, other))
        self.assertEqual(draft.replacements, ())
        self.assertEqual(draft.groups, self.preview(self.choice, other).groups)
        self.assertEqual([row.source.id for row in draft.items], [self.weekly, self.daily])
        self.assertEqual(draft.items[0].steps[1].action, "查看窗口")
        self.assertEqual(draft.items[1].source.item.sheet_name, "Checklist - Daily")
        self.assertEqual(draft.items[0].acceptance, "复核结果")
        with self.assertRaises(FrozenInstanceError):
            draft.templates = ()
        again = self.save(*draft.templates, expected_number=1, reason="再次复核")
        self.assertEqual(again.summary.number, 2)
        self.assertEqual(self.counts(), (1, 2, 2, 4))
        self.assertEqual(asset_plan_history(self.asset.pk), (again.summary, result.summary))
        self.assertEqual(read_asset_plan_draft(self.asset.pk, number=1), draft)
        self.assertEqual(read_asset_plan_draft(self.asset.pk).summary, again.summary)
        self.assertEqual(self.rejected("plan_conflict", other, expected_number=1).current_number, 2)

    def test_identity_survives_removal_reselection_and_asset_renumbering(self):
        second = self.make_asset("B")
        self.save(self.choice)
        original = PlanItem.objects.get().task_id
        self.save(self.choice, asset_id=second.pk)
        self.asset.asset_code = "A2"
        self.asset.save()
        daily = replace(self.choice, item_ids=(self.daily,))
        self.save(daily, expected_number=1)
        self.save(self.publish(self.draft, self.weekly), expected_number=2)
        self.assertEqual(self.counts(), (2, 4, 3, 4))
        self.assertEqual(PlanItem.objects.get(version__number=3).task_id, original)
        self.assertNotEqual(PlanItem.objects.get(task__asset=second).task_id, original)
        self.assertEqual(read_asset_plan_draft(self.asset.pk, number=1).asset.asset_code, "A2")
        self.assertEqual(read_asset_plan_draft(self.asset.pk, number=2).templates, (daily,))
        self.assertEqual(len(asset_plan_history(second.pk)), 1)

    def test_explicit_catalog_change_requires_new_rows(self):
        self.save(replace(self.choice, item_ids=(self.daily,)))
        original = PlanItem.objects.get().task_id
        other = self.catalog(("001", "读数"), ("1", "观察"))
        self.approve(other)
        draft = self.content(other)
        one = other.items.get(task_id="1").pk
        extra = replace(draft.items[1], catalog_item_id=one)
        changed = self.publish(replace(draft, items=(*draft.items, extra)), draft.items[1].catalog_item_id, one)
        wrong = replace(changed, item_ids=(self.daily,))
        exc = self.rejected("plan_selection_invalid", wrong, catalog_id=other.pk, expected_number=1)
        self.blocked(exc.preview, "unknown_item")
        self.save(changed, catalog_id=other.pk, expected_number=1)
        self.assertEqual(PlanItem.objects.get(version__number=2, position=1).task_id, original)
        self.assertNotEqual(PlanItem.objects.get(version__number=2, position=2).task_id, original)
        self.assertEqual(read_asset_plan_draft(self.asset.pk, number=1).summary.catalog_id, self.catalog_a.pk)
        self.assertEqual(read_asset_plan_draft(self.asset.pk).summary.catalog_id, other.pk)

    def test_replacement_preserves_original_requirements_and_requires_reselection(self):
        self.save(self.choice)
        copy_template_draft(self.key, number=1, actor=self.actor, reason="新依据")
        weekly = replace(self.draft.items[0], acceptance="新版验收")
        revise_template(self.key, replace(self.draft, items=(weekly,)), expected_number=2, actor=self.actor)
        self.submit(3)
        self.save(self.choice, expected_number=1)
        self.assertEqual(read_asset_plan_draft(self.asset.pk).replacements, ())
        self.resolve(3)
        old = read_asset_plan_draft(self.asset.pk)
        change, = old.replacements
        self.assertEqual((change.template_id, change.number, change.current_number), (self.key, 1, 3))
        self.assertEqual(old.items[0].acceptance, "复核结果")
        self.blocked(self.rejected("plan_selection_invalid", *old.templates, expected_number=2).preview,
                     "template_changed")
        self.save(replace(self.choice, number=3), expected_number=2)
        self.assertEqual(read_asset_plan_draft(self.asset.pk).items[0].acceptance, "新版验收")
        self.assertEqual(read_asset_plan_draft(self.asset.pk, number=2), old)
        self.assertEqual(AssetTask.objects.count(), 1)

    def test_removing_superseded_source_is_allowed(self):
        other = self.publish(self.draft, self.daily)
        self.save(self.choice, other)
        copy_template_draft(self.key, number=1, actor=self.actor, reason="调整")
        self.submit(2)
        self.resolve(2)
        self.save(other, expected_number=1)
        self.assertEqual(read_asset_plan_draft(self.asset.pk).templates, (other,))

    def test_bad_reads_never_fall_back(self):
        self.assertEqual(asset_plan_history(self.asset.pk), ())
        self.assert_error("plan_not_found", read_asset_plan_draft, self.asset.pk)
        self.save(self.choice)
        for key in (uuid4(), str(self.asset.pk), None):
            self.assert_error("asset_not_found", read_asset_plan_draft, key)
            self.assert_error("asset_not_found", asset_plan_history, key)
        for number in (True, 1.0, "1", 0, -1, 2, 2**80):
            self.assert_error("plan_not_found", read_asset_plan_draft, self.asset.pk, number=number)

    def test_plan_missing_its_entire_history_cannot_be_treated_as_new(self):
        AssetPlan._writer.bulk_create([AssetPlan(asset=self.asset)])
        self.rejected("plan_inconsistent", self.choice)

    def test_invalid_or_interrupted_edit_leaves_the_last_draft_unchanged(self):
        self.save(self.choice)
        original = read_asset_plan_draft(self.asset.pk)
        self.rejected("plan_selection_invalid", expected_number=1)
        self.rejected("plan_selection_invalid", self.choice, self.publish(self.draft, self.weekly), expected_number=1)
        daily = replace(self.choice, item_ids=(self.daily,))
        with patch.object(PlanItem._writer, "bulk_create", side_effect=IntegrityError("中断")):
            with self.assertRaises(IntegrityError):
                self.save(daily, expected_number=1)
        self.assertEqual(self.counts(), (1, 1, 1, 1))
        self.assertEqual(read_asset_plan_draft(self.asset.pk), original)
        self.assertEqual(self.save(daily, expected_number=1).summary.number, 2)

    def test_read_cost_is_independent_of_row_and_step_count(self):
        other = self.make_asset("B")
        daily = self.draft.items[1]
        small = self.publish(replace(self.draft, items=(daily,)), self.daily)
        extra = replace(daily, catalog_item_id=self.catalog_a.items.get(task_id="O-1").pk, steps=daily.steps * 9)
        large = self.publish(replace(self.draft, items=(*self.draft.items, extra)),
                             extra.catalog_item_id, self.daily, self.weekly)
        self.save(small)
        self.save(large, asset_id=other.pk)

        def capture(asset):
            with CaptureQueriesContext(connection) as queries:
                draft = read_asset_plan_draft(asset.pk)
                self.assertEqual(asset_plan_history(asset.pk), (draft.summary,))
            for sql in queries:
                self.assertTrue(sql["sql"].lstrip().upper().startswith("SELECT "), sql)
                self.assertNotIn("FOR UPDATE", sql["sql"].upper())
            return len(queries)

        self.assertEqual(capture(self.asset), capture(other))


class PlanIntegrityTests(PlanFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.other = self.publish(self.draft, self.daily)
        self.save(self.other)
        self.save(self.choice, expected_number=1)
        self.latest = AssetPlanVersion.objects.get(number=2)
        self.row = self.latest.items.get()

    def verify_blocked(self):
        self.assertEqual([s.number for s in asset_plan_history(self.asset.pk)], [2, 1])
        self.assertEqual(read_asset_plan_draft(self.asset.pk, number=1).templates, (self.other,))
        with self.assertRaises(ValidationError) as raised:
            read_asset_plan_draft(self.asset.pk)
        self.assertEqual(raised.exception.code, "plan_inconsistent")
        failure = self.rejected("plan_inconsistent", self.other, expected_number=2)
        self.assertEqual(failure.params["number"], 2)
        self.assertTrue(failure.params["reason"])

    def test_missing_row_blocks_even_complete_replacement_until_restored(self):
        PlanItem._writer.filter(pk=self.row.pk).delete()
        self.verify_blocked()
        PlanItem._writer.bulk_create([self.row])
        self.assertEqual(self.save(self.other, expected_number=2).summary.number, 3)

    def test_foreign_task_and_wrong_key_or_position(self):
        second = self.make_asset("B")
        self.save(self.choice, asset_id=second.pk)
        foreign = AssetTask.objects.get(asset=second)
        wrong = AssetTask.objects.get(asset=self.asset, task_key="001")
        row = PlanItem._writer.filter(pk=self.row.pk)
        for changes in (dict(task=foreign), dict(task=wrong), dict(position=2)):
            with self.subTest(changes=changes):
                row.update(**changes)
                self.verify_blocked()
                row.update(task_id=self.row.task_id, position=1)

    def test_inconsistent_catalog_or_approval_evidence(self):
        other = self.catalog(("001", "读数"), ("1", "另一项"))
        self.approve(other)
        version = AssetPlanVersion._writer.filter(pk=self.latest.pk)
        version.update(review=other.reviews.get())
        self.verify_blocked()
        version.update(review=self.first.review)
        TemplateDecision._writer.filter(review__template_id=self.key).update(reference="")
        self.verify_blocked()

    def test_broken_approval_chain_after_replacement(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="修订")
        self.submit(2)
        self.resolve(2)
        TemplateReview._writer.filter(template_id=self.key, status="effective").update(baseline=None)
        self.verify_blocked()

    def test_one_template_cannot_supply_two_versions_in_a_draft(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="修订")
        self.submit(2)
        self.resolve(2)
        second = TemplateReview.objects.get(template_id=self.key, status="effective").version
        task = AssetTask.objects.get(asset=self.asset, task_key="001")
        PlanItem._writer.bulk_create([
            PlanItem(version=self.latest, task=task, template_item=second.items.get(position=2), position=2)
        ])
        AssetPlanVersion._writer.filter(pk=self.latest.pk).update(item_count=2)
        self.verify_blocked()

    def publish_new_standard(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="调整标准")
        item = replace(self.draft.items[0], acceptance="新版验收")
        changed = revise_template(self.key, replace(self.draft, items=(item,)), expected_number=2, actor=self.actor)
        self.submit(3)
        self.resolve(3)
        return changed.items.get()

    def test_cannot_repoint_old_draft_to_later_approval(self):
        new_item = self.publish_new_standard()
        self.assertEqual(read_asset_plan_draft(self.asset.pk).items[0].acceptance, "复核结果")
        PlanItem._writer.filter(pk=self.row.pk).update(template_item=new_item)
        self.verify_blocked()

    def test_cannot_repoint_new_draft_to_already_superseded_approval(self):
        self.publish_new_standard()
        self.save(replace(self.choice, number=3), expected_number=2)
        self.assertEqual(read_asset_plan_draft(self.asset.pk).items[0].acceptance, "新版验收")
        copy_template_draft(self.key, number=3, actor=self.actor, reason="再次换版")
        self.submit(4)
        self.resolve(4)
        self.assertEqual(read_asset_plan_draft(self.asset.pk, number=2).items[0].acceptance, "复核结果")
        PlanItem._writer.filter(version__number=3).update(template_item=self.row.template_item)
        self.assert_error("plan_inconsistent", read_asset_plan_draft, self.asset.pk)
        self.rejected("plan_inconsistent", self.other, expected_number=3)

    def test_missing_revision_blocks_later_drafts_but_keeps_summaries(self):
        AssetPlanVersion._writer.filter(pk=self.latest.pk).update(number=3)
        self.assertEqual([s.number for s in asset_plan_history(self.asset.pk)], [3, 1])
        self.assertEqual(read_asset_plan_draft(self.asset.pk, number=1).templates, (self.other,))
        self.assert_error("plan_inconsistent", read_asset_plan_draft, self.asset.pk)
        error = self.rejected("plan_inconsistent", self.other, expected_number=3)
        self.assertEqual(error.params["number"], 3)
        AssetPlanVersion._writer.filter(pk=self.latest.pk).update(number=2)
        self.assertEqual(self.save(self.other, expected_number=2).summary.number, 3)
