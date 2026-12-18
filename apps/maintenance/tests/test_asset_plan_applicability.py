from dataclasses import FrozenInstanceError, replace
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.maintenance.asset_plan_applicability import Judgment, read_applicability, save_applicability
from apps.maintenance.models import ApplicabilityItem, ApplicabilityReview, AssetPlanVersion, PlanItem
from apps.maintenance.template_reviews import copy_template_draft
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

    def read(self, **kwargs):
        return read_applicability(self.asset.pk, **kwargs)

    def review(self, *changes, **kwargs):
        options = dict(draft_number=1, expected_number=0, actor=self.actor, reason=" 现场复核 ", changes=changes)
        return save_applicability(self.asset.pk, **(options | kwargs))

    def reject(self, code, *changes, **kwargs):
        before = (ApplicabilityReview.objects.count(), ApplicabilityItem.objects.count())
        with self.assertRaises(ValidationError) as caught:
            self.review(*changes, **kwargs)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual((ApplicabilityReview.objects.count(), ApplicabilityItem.objects.count()), before)
        return caught.exception.params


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


class ReviewTests(ApplicabilityFixture, TestCase):
    def test_only_selected_rows_start_pending_without_writes(self):
        alternative = self.publish(self.draft, self.daily)
        self.save(self.choice, alternative, expected_number=1)
        with CaptureQueriesContext(connection) as queries:
            view = self.read()
        self.assertTrue(all(q["sql"].lstrip().startswith("SELECT ") for q in queries))
        self.assertEqual((view.number, view.summary, view.draft.summary.number), (0, None, 2))
        self.assertEqual(view.pending, view.items)
        self.assertEqual((view.operator.pending, view.maintenance.pending), (1, 1))
        self.assertEqual(view.warnings, ("maintenance_pending",))
        self.assertEqual([item.source.template_id for item in view.items], [self.key, alternative.template_id])
        self.assertEqual(view.items[0].source.steps[1].action, "查看窗口")
        self.assertTrue(all(item.origin is None for item in view.items))
        self.assertEqual(ApplicabilityReview.objects.count(), 0)
        with self.assertRaises(FrozenInstanceError):
            view.items[0].note = "x"

    def test_partial_review_retains_the_original_actor(self):
        first = self.review(Judgment(self.m, "excluded", " 未安装过滤器 "))
        self.assertEqual((first.items[0].note, first.summary.reason), ("未安装过滤器", "现场复核"))
        self.assertEqual(first.items[0].origin, first.summary)
        self.assertIsNone(first.items[1].origin)
        self.assertTrue(timezone.is_aware(first.summary.created_at))
        self.assertEqual((first.maintenance.excluded, first.operator.pending), (1, 1))
        second = self.review(Judgment(self.o, "applicable", "手册第4节"), expected_number=1, actor=self.peer)
        self.assertEqual((first.number, second.number), (1, 2))
        self.assertEqual(second.items[0].origin, first.summary)
        self.assertEqual(second.items[1].origin, second.summary)
        self.assertEqual((first.summary.actor_id, second.summary.actor_id), (self.actor.pk, self.peer.pk))
        self.assertEqual((second.operator.applicable, second.pending), (1, ()))
        self.assertEqual(second.warnings, ("maintenance_plan_or_exemption_required",))
        self.assertEqual(self.read(), second)
        self.assertEqual(self.read(review_number=1), first)
        self.assertEqual(self.counts(), (1, 1, 2, 2))
        self.assertEqual(ApplicabilityItem.objects.count(), 4)

    def test_reaffirm_reset_and_clear_pending_note(self):
        decision = Judgment(self.m, "applicable", "机型一致")
        self.review(decision)
        same = self.review(decision, expected_number=1, actor=self.peer)
        self.assertEqual(same.items[0].origin.number, 2)
        self.assertEqual(same.warnings, ())
        self.review(Judgment(self.m, "pending", "待查"), expected_number=2)
        self.reject("required", Judgment(self.m, "pending"), expected_number=3, reason=" ")
        cleared = self.review(Judgment(self.m, "pending"), expected_number=3, reason="清空备注")
        self.assertEqual((cleared.items[0].note, cleared.items[0].origin.number), ("", 4))
        self.assertEqual(self.read(review_number=3).items[0].note, "待查")

    def test_batch_errors_are_located_and_atomic(self):
        valid = Judgment(self.o, "applicable", "图纸")
        for item in (None, Judgment(True, "pending"), Judgment(1.0, "pending"), Judgment(0, "pending"),
                     Judgment(2**80, "pending"), Judgment(self.m, None), Judgment(self.m, "wrong"),
                     Judgment(self.m, "pending", 1), Judgment(self.m, "applicable", "  "),
                     Judgment(self.m, "excluded"), Judgment(self.m, "excluded", "a\x00b"), valid):
            with self.subTest(item=item):
                params = self.reject("invalid_judgment", valid, item)
                self.assertIn("changes[1]", params["path"])
        for changes in ((), None, "M01", {self.m}):
            self.reject("invalid_judgment", changes=changes)
        for reason in (None, "", " ", 4, "\x00"):
            self.reject("required", valid, reason=reason)

    def test_strict_numbers_missing_data_and_stale_actor(self):
        change = Judgment(self.m, "pending")
        for value in (None, -1, 2**31, "1", True, 0.0):
            self.reject("invalid_number", change, expected_number=value)
            self.reject("invalid_number", change, draft_number=value)
        self.reject("invalid_number", change, draft_number=0)
        for value in (-1, True, "1", 0, 1.0, 2**31):
            self.assert_error("plan_not_found", self.read, draft_number=value)
            self.assert_error("review_not_found", self.read, review_number=value)
        self.assert_error("review_not_found", self.read, review_number=1)
        self.assert_error("asset_not_found", read_applicability, uuid4())
        self.assert_error("plan_not_found", read_applicability, self.make_asset("B").pk)
        type(self.peer).objects.filter(pk=self.peer.pk).delete()
        for actor in (None, self.peer, type(self.actor)()):
            self.reject("invalid_actor", change, actor=actor)

    def test_replay_old_draft_and_foreign_ids(self):
        change = Judgment(self.m, "excluded", "不含组件")
        self.review(change)
        self.assertEqual(self.reject("review_conflict", change), {"draft_number": 1, "review_number": 1})
        other = self.make_asset("B")
        self.save(self.both, asset_id=other.pk)
        foreign = read_applicability(other.pk).items[0].plan_item_id
        self.reject("invalid_judgment", Judgment(foreign, "pending"), expected_number=1)
        self.save(self.both, expected_number=1)
        self.assertEqual(self.reject("review_conflict", change, expected_number=1),
                         {"draft_number": 2, "review_number": 0})
        self.reject("invalid_judgment", change, draft_number=2)
        self.assertEqual(self.read(draft_number=1).items[0].status, "excluded")

    def test_operator_only_and_other_never_grant_an_exemption(self):
        key = self.catalog_a.items.get(task_id="O-1").pk
        item = replace(self.draft.items[1], catalog_item_id=key)
        self.save(self.publish(replace(self.draft, items=(item,)), key), expected_number=1)
        view = self.read()
        self.assertEqual(view.warnings, ("maintenance_plan_or_exemption_required",))
        pk = view.items[0].plan_item_id
        result = self.review(Judgment(pk, "applicable", "手册"), draft_number=2)
        self.assertEqual(result.warnings, ("maintenance_plan_or_exemption_required", "cadence_required"))
        self.assertEqual(result.cadence_required, result.items)
        self.assertEqual(self.read().items[0].source.source.item.task_id, "O-1")

    def test_pending_and_rejected_are_not_replacements(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="校对")
        self.submit(2)
        change = Judgment(self.o, "pending", "待查")
        self.review(change)
        self.resolve(2, passed=False)
        self.review(change, expected_number=1)
        copy_template_draft(self.key, number=2, actor=self.actor, reason="修订")
        self.submit(3)
        self.resolve(3)
        self.assertEqual(self.read().draft.replacements[0].current_number, 3)
        self.reject("review_stale_template", change, expected_number=2)

    def test_database_error_leaves_no_snapshot_or_gap(self):
        change = Judgment(self.m, "applicable", "手册")
        self.review(change)
        with patch.object(ApplicabilityItem._writer, "bulk_create", side_effect=IntegrityError("中断")):
            with self.assertRaises(IntegrityError):
                self.review(change, expected_number=1)
        self.assertEqual((ApplicabilityReview.objects.count(), ApplicabilityItem.objects.count()), (1, 2))
        self.assertEqual(self.review(change, expected_number=1).number, 2)
