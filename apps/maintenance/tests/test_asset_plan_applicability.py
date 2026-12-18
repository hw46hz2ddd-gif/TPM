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

from apps.maintenance.asset_plan_applicability import (
    Judgment, applicability_history, read_applicability, save_applicability,
)
from apps.maintenance.models import (
    ApplicabilityItem, ApplicabilityReview, AssetPlanVersion, PlanItem, TemplateDecision,
)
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

    def history(self, **kwargs):
        return applicability_history(self.asset.pk, **kwargs)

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
                              note="手册", origin=self.header, is_explicit=True)
        ])

    def test_schema_rejects_duplicates_zeroes_and_invalid_states(self):
        for invalid in (
            ApplicabilityReview(**self.fields, number=1, item_count=2),
            ApplicabilityReview(**self.fields, number=0, item_count=2),
            ApplicabilityReview(**self.fields, number=2, item_count=0),
            ApplicabilityItem(review=self.header, plan_item=self.row, status="pending", is_explicit=False),
            ApplicabilityItem(review=self.header, plan_item=self.operator, status="unknown", is_explicit=False),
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

    def test_invalid_number_names_the_input(self):
        for field in ("draft_number", "expected_number"):
            with self.subTest(field=field):
                params = self.reject("invalid_number", Judgment(self.m, "pending"), **{field: True})
                self.assertEqual(params, {"path": field})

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

    def test_clock_before_draft_rolls_back_first_review(self):
        change = Judgment(self.m, "applicable", "手册")
        with patch.object(timezone, "now", return_value=self.version.created_at - timedelta(seconds=1)):
            self.reject("review_time_conflict", change)
        self.assertEqual(self.read().number, 0)
        self.assertEqual(self.review(change), self.read())

    def test_clock_before_inherited_origin_rolls_back_only_new_review(self):
        start = self.version.created_at
        with patch.object(timezone, "now", return_value=start + timedelta(seconds=2)):
            first = self.review(Judgment(self.m, "applicable", "手册"))
        change = Judgment(self.o, "pending", "待查")
        with patch.object(timezone, "now", return_value=start + timedelta(seconds=1)):
            self.reject("review_time_conflict", change, expected_number=1)
        self.assertEqual(self.read(), first)
        with patch.object(timezone, "now", return_value=first.summary.created_at):
            second = self.review(change, expected_number=1)
        self.assertEqual(second.number, 2)
        self.assertEqual(second, self.read())

    def test_database_error_leaves_no_snapshot_or_gap(self):
        change = Judgment(self.m, "applicable", "手册")
        self.review(change)
        with patch.object(ApplicabilityItem._writer, "bulk_create", side_effect=IntegrityError("中断")):
            with self.assertRaises(IntegrityError):
                self.review(change, expected_number=1)
        self.assertEqual((ApplicabilityReview.objects.count(), ApplicabilityItem.objects.count()), (1, 2))
        self.assertEqual(self.review(change, expected_number=1).number, 2)


class AdjacentDraftTests(ApplicabilityFixture, TestCase):
    def test_new_draft_shows_only_last_review_for_reference(self):
        self.assertIsNone(self.read().previous)
        self.review(Judgment(self.m, "applicable", "旧"))
        self.review(Judgment(self.m, "excluded", "无此部件"), expected_number=1)
        self.asset.asset_code = "A2"
        self.asset.save()
        self.save(self.both, expected_number=1)
        view = self.read()
        self.assertEqual(view.pending, view.items)
        self.assertTrue(all(not item.note and item.origin is None for item in view.items))
        previous = view.previous
        self.assertEqual((previous.draft_number, previous.review_number, previous.state), (1, 2, "reviewed"))
        match = previous.matches[0]
        self.assertEqual((match.plan_item_id, match.item.plan_item_id), (view.items[0].plan_item_id, self.m))
        self.assertEqual((match.item.status, match.item.note, match.changes), ("excluded", "无此部件", ()))
        self.assertEqual(previous.matches[1].item.status, "pending")
        later = self.review(Judgment(view.items[0].plan_item_id, "pending"), draft_number=2)
        self.assertEqual(later.previous, previous)
        self.assertEqual(later.items[0].origin.number, 1)
        self.assertEqual(self.read(draft_number=1).number, 2)

    def test_never_skips_an_intervening_draft(self):
        self.review(Judgment(self.m, "excluded", "无"))
        self.save(replace(self.choice, item_ids=(self.daily,)), expected_number=1)
        self.save(self.choice, expected_number=2)
        self.assertEqual(self.read().previous.state, "unreviewed")
        self.assertEqual(self.read().previous.draft_number, 2)
        self.review(Judgment(self.read().items[0].plan_item_id, "pending"), draft_number=3)
        self.save(replace(self.choice, item_ids=(self.daily,)), expected_number=3)
        self.assertEqual(self.read().previous.matches, ())

    def test_template_replacement_and_catalog_change_are_explicit(self):
        self.review(Judgment(self.o, "applicable", "核验"))
        copy_template_draft(self.key, number=1, actor=self.actor, reason="修订")
        self.submit(2)
        self.resolve(2)
        self.save(replace(self.both, number=2), expected_number=1)
        view = self.read()
        self.assertEqual(view.previous.matches[1].changes, ("version",))
        self.review(Judgment(view.items[1].plan_item_id, "applicable", "复查"), draft_number=2)
        other = self.catalog(("001", "读数"), ("1", "观察"))
        self.approve(other)
        draft = self.content(other)
        new = other.items.get(task_id="1").pk
        extra = replace(draft.items[1], catalog_item_id=new)
        choice = self.publish(replace(draft, items=(*draft.items, extra)), draft.items[1].catalog_item_id, new)
        self.save(choice, catalog_id=other.pk, expected_number=2)
        view = self.read()
        match, = view.previous.matches
        self.assertEqual(match.item.source.source.item.task_id, "001")
        self.assertIn("template", match.changes)
        self.assertIn("catalog", match.changes)
        self.assertEqual(view.pending, view.items)

    def test_broken_previous_comparison_does_not_block_current(self):
        self.review(Judgment(self.m, "pending", "等资料"))
        self.save(self.choice, expected_number=1)
        ApplicabilityItem._writer.filter(plan_item_id=self.m).delete()
        view = self.read()
        self.assertEqual((view.previous.state, view.previous.matches), ("unavailable", ()))
        self.assertTrue(view.previous.reason)
        new = self.review(Judgment(view.items[0].plan_item_id, "applicable", "确认"), draft_number=2)
        self.assertEqual(new.number, 1)
        self.assertTrue(self.history(draft_number=1).reviews[0].damaged)


class ReviewIntegrityTests(ApplicabilityFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.first = self.review(Judgment(self.m, "applicable", "图纸"), Judgment(self.o, "excluded", "缺附件"))
        self.m1 = ApplicabilityItem._writer.filter(review__number=1, plan_item_id=self.m)

    def blocked_review(self, number):
        with self.assertRaises(ValidationError) as caught:
            self.read()
        self.assertEqual(caught.exception.code, "review_inconsistent")
        params = self.reject("review_inconsistent", Judgment(self.m, "pending"), Judgment(self.o, "pending"),
                             expected_number=number)
        self.assertEqual((params["draft_number"], params["review_number"]), (1, number))
        self.assertTrue(params["reason"])
        self.assertTrue(self.history().reviews[0].damaged)

    def test_older_identical_judgment_cannot_replace_last_reaffirmation(self):
        second = self.review(Judgment(self.m, "applicable", "图纸"), expected_number=1, actor=self.peer)
        third = self.review(Judgment(self.o, "pending"), expected_number=2)
        self.assertEqual(third.items[0].origin, second.summary)
        ApplicabilityItem._writer.filter(review__number=3, plan_item_id=self.m).update(
            origin=ApplicabilityReview.objects.get(number=1))
        self.blocked_review(3)
        self.assertEqual(self.read(review_number=2), second)
        self.assertEqual([r.damaged for r in self.history().reviews], [True, False, False])

    def test_inherited_row_cannot_be_reassigned_to_current_reviewer(self):
        self.review(Judgment(self.o, "pending"), expected_number=1, actor=self.peer)
        ApplicabilityItem._writer.filter(review__number=2, plan_item_id=self.m).update(
            origin=ApplicabilityReview.objects.get(number=2))
        self.blocked_review(2)

    def test_explicit_pending_cannot_lose_its_origin_when_carried_forward(self):
        self.review(Judgment(self.m, "pending"), expected_number=1)
        self.review(Judgment(self.o, "pending"), expected_number=2)
        ApplicabilityItem._writer.filter(review__number=3, plan_item_id=self.m).update(origin=None)
        self.blocked_review(3)

    def test_damaged_prior_row_only_blocks_its_dependents(self):
        self.review(Judgment(self.m, "pending"), expected_number=1)
        self.m1.delete()
        self.assertEqual([r.damaged for r in self.history().reviews], [False, True])
        self.assertEqual(self.read().items[1].origin, self.first.summary)
        self.assert_error("review_inconsistent", self.read, review_number=1)
        self.assertEqual(self.review(Judgment(self.m, "pending"), expected_number=2).number, 3)

    def test_all_rejudged_rows_are_independent(self):
        self.review(Judgment(self.m, "pending"), Judgment(self.o, "pending"), expected_number=1)
        self.m1.delete()
        self.assertEqual(self.read().number, 2)
        self.assertEqual(self.review(Judgment(self.m, "pending"), expected_number=2).number, 3)

    def test_missing_actual_origin_blocks_until_repaired(self):
        self.review(Judgment(self.o, "pending"), expected_number=1)
        row = self.m1.get()
        self.m1.delete()
        self.blocked_review(2)
        ApplicabilityItem._writer.bulk_create([row])
        self.assertEqual(self.review(Judgment(self.m, "pending"), expected_number=2).number, 3)

    def test_missing_current_row_and_unverified_header(self):
        review = ApplicabilityReview._writer.all()
        review.update(reason=" ")
        self.blocked_review(1)
        review.update(reason="重新核对")
        self.m1.delete()
        self.blocked_review(1)

    def test_future_cyclic_or_mismatched_origin(self):
        self.review(Judgment(self.o, "pending"), expected_number=1)
        second = ApplicabilityReview.objects.get(number=2)
        self.m1.update(origin=second)
        self.assert_error("review_inconsistent", self.read, review_number=1)
        self.blocked_review(2)
        self.m1.update(origin=ApplicabilityReview.objects.get(number=1), note="不同判断")
        self.blocked_review(2)
        self.m1.update(note="图纸")
        self.assertEqual(self.read().number, 2)

    def test_foreign_origin_and_false_pending(self):
        self.save(self.both, expected_number=1)
        row = self.read().items[0]
        self.review(Judgment(row.plan_item_id, "pending"), draft_number=2)
        rows = ApplicabilityItem._writer.filter(review__version__number=2)
        rows.filter(plan_item_id=row.plan_item_id).update(origin=ApplicabilityReview.objects.get(version=self.version))
        self.assert_error("review_inconsistent", self.read)
        rows.filter(plan_item_id=row.plan_item_id).update(origin=ApplicabilityReview.objects.get(version__number=2))
        self.assertEqual(self.read().number, 1)
        rows.exclude(plan_item_id=row.plan_item_id).update(note="未署名的说明")
        self.assert_error("review_inconsistent", self.read)

    def test_reassigned_header_cannot_restore_a_superseded_judgment(self):
        self.review(Judgment(self.m, "excluded", "未装配"), expected_number=1)
        other = self.make_asset("B")
        self.save(self.both, asset_id=other.pk)
        target = AssetPlanVersion.objects.get(plan__asset=other)
        moved = ApplicabilityReview._writer.filter(number=2)
        moved.update(version=target)
        self.blocked_review(2)
        self.assert_error("review_inconsistent", self.read, review_number=2)
        self.assertEqual(self.read(review_number=1), self.first)
        self.reject("review_conflict", Judgment(self.o, "pending"), expected_number=1)
        self.assertEqual([r.damaged for r in self.history().reviews], [True, False])
        moved.update(version=self.version)
        self.assertEqual(self.read().items[0].status, "excluded")
        self.assertEqual(self.review(Judgment(self.o, "pending"), expected_number=2).number, 3)

    def test_misplaced_header_does_not_disclose_another_assets_summary(self):
        other = self.make_asset("B")
        self.save(self.both, asset_id=other.pk)
        target = AssetPlanVersion.objects.get(plan__asset=other)
        ApplicabilityReview._writer.update(version=target)
        self.assert_error("review_inconsistent", read_applicability, other.pk)
        entry, = applicability_history(other.pk).reviews
        self.assertTrue(entry.damaged)
        self.assertEqual(entry.summary.number, 1)
        self.assertIsNone(entry.summary.actor_id)
        self.assertFalse(entry.summary.reason)
        self.blocked_review(1)

    def test_misplaced_first_header_does_not_freeze_independent_second_review(self):
        second = self.review(Judgment(self.m, "pending"), Judgment(self.o, "pending"), expected_number=1)
        other = self.make_asset("B")
        self.save(self.both, asset_id=other.pk)
        target = AssetPlanVersion.objects.get(plan__asset=other)
        ApplicabilityReview._writer.filter(number=1).update(version=target)
        self.assertEqual([r.damaged for r in self.history().reviews], [False, True])
        self.assertEqual(self.read(), second)
        self.assertEqual(self.review(Judgment(self.o, "pending"), expected_number=2).number, 3)

    def test_one_stray_detail_does_not_claim_another_drafts_history(self):
        other = self.make_asset("B")
        self.save(self.both, asset_id=other.pk)
        self.m1.update(plan_item=PlanItem.objects.get(version__plan__asset=other, position=1))
        self.blocked_review(1)
        self.assertEqual(read_applicability(other.pk).number, 0)
        self.assertEqual(applicability_history(other.pk).reviews, ())

    def test_same_number_keeps_the_verified_local_review_in_either_creation_order(self):
        for first in ("A", "B"):
            with self.subTest(first=first):
                assets = {key: self.make_asset(key + first) for key in ("A", "B")}
                rows = {}
                saved = {}
                for key in (first, "A" if first == "B" else "B"):
                    asset = assets[key]
                    self.save(self.choice, asset_id=asset.pk)
                    rows[key] = PlanItem.objects.get(version__plan__asset=asset)
                    saved[key] = save_applicability(
                        asset.pk, draft_number=1, expected_number=0, actor=self.peer, reason=key,
                        changes=(Judgment(rows[key].pk, "applicable", key),),
                    )
                ApplicabilityItem._writer.filter(plan_item=rows["A"]).update(plan_item=rows["B"])
                self.assert_error("review_inconsistent", read_applicability, assets["A"].pk)
                self.assertEqual(read_applicability(assets["B"].pk), saved["B"])
                local, disputed = applicability_history(assets["B"].pk).reviews
                self.assertEqual(local.summary, saved["B"].summary)
                self.assertFalse(local.damaged)
                self.assertTrue(disputed.damaged)
                self.assertIsNone(disputed.summary.actor_id)

    def test_last_representable_review_number_cannot_overflow(self):
        limit = 2**31 - 1
        ApplicabilityReview._writer.update(number=limit)
        self.reject("review_number_exhausted", Judgment(self.o, "pending"), expected_number=limit)
        self.assertEqual(self.read().number, limit)

    def test_history_reports_missing_numbers_without_fabricating_headers(self):
        for number in (1, 2):
            self.review(Judgment(self.m, "pending"), Judgment(self.o, "pending"), expected_number=number)
        ApplicabilityItem._writer.filter(review__number=2).delete()
        ApplicabilityReview._writer.filter(number=2).delete()
        history = self.history()
        self.assertEqual([r.summary.number for r in history.reviews], [3, 1])
        self.assertEqual(history.missing_ranges, ((2, 2),))
        self.assertEqual(history.reviews[1].summary, self.first.summary)
        self.assertEqual(self.read().number, 3)
        self.assert_error("review_not_found", self.read, review_number=2)

    def test_damaged_approval_keeps_history_visible(self):
        TemplateDecision._writer.filter(review__template_id=self.key).update(reference="")
        self.assert_error("plan_inconsistent", self.read)
        self.reject("plan_inconsistent", Judgment(self.o, "pending"), expected_number=1)
        self.assertTrue(self.history().reviews[0].damaged)

    def test_queries_do_not_grow_with_items_or_steps(self):
        def capture(label, choice):
            asset = self.make_asset(label)
            self.save(choice, asset_id=asset.pk)
            initial = read_applicability(asset.pk)
            changes = [Judgment(i.plan_item_id, "applicable", "复核") for i in initial.items]
            for n in (0, 1):
                save_applicability(asset.pk, draft_number=1, expected_number=n, actor=self.peer,
                                   reason="复核", changes=changes if not n else changes[:1])
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(read_applicability(asset.pk).number, 2)
                self.assertEqual(len(applicability_history(asset.pk).reviews), 2)
            for sql in queries:
                self.assertTrue(sql["sql"].lstrip().startswith("SELECT "), sql)
                self.assertNotIn("FOR UPDATE", sql["sql"].upper())
            return len(queries)

        daily = self.draft.items[1]
        small = self.publish(replace(self.draft, items=(daily,)), self.daily)
        extra = replace(daily, catalog_item_id=self.catalog_a.items.get(task_id="O-1").pk, steps=daily.steps * 9)
        big = self.publish(replace(self.draft, items=(*self.draft.items, extra)),
                           extra.catalog_item_id, self.daily, self.weekly)
        self.assertEqual(capture("S", small), capture("L", big))
