from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.maintenance.models import CatalogDecision, TemplateDecision, TemplateReview, TemplateStep
from apps.maintenance.template_reviews import (
    copy_template_draft, decide_template, effective_template, submit_template, template_status,
)
from apps.maintenance.template_versions import create_template, read_template, revise_template
from apps.maintenance.tests.test_template_versions import TemplateFixture


class ReviewFixture(TemplateFixture):
    def setUp(self):
        super().setUp()
        self.approve(self.catalog_a)
        self.first = create_template(self.draft, actor=self.actor)
        self.key = self.first.template_id

    def submit(self, number=1, **kwargs):
        options = {"actor": self.actor, "reference": " 送审记录 "} | kwargs
        return submit_template(self.key, number=number, **options)

    def resolve(self, number=1, passed=True, **kwargs):
        options = {"actor": self.actor, "reason": " 已逐项核对 ", "reference": " 决定依据 "} | kwargs
        return decide_template(self.key, number=number, passed=passed, **options)

    def edit(self, number=1):
        return revise_template(self.key, self.draft, expected_number=number, actor=self.actor)


class SubmissionTests(ReviewFixture, TestCase):
    def test_submit_freezes_latest(self):
        review = self.submit()
        self.assertEqual((review.status, review.version_id, review.baseline_id), ("pending", self.first.pk, None))
        self.assertEqual((review.template_id, review.submitted_by, review.reference), (self.key, self.actor, "送审记录"))
        self.assertTrue(timezone.is_aware(review.submitted_at))
        self.assert_error("template_conflict", self.submit)
        self.assert_error("template_conflict", self.edit)
        self.assertEqual(self.first.template.versions.count(), 1)
        self.assertFalse(TemplateDecision.objects.exists())

    def test_older_unsent_draft_cannot_be_submitted(self):
        latest = self.edit()
        self.assert_error("template_conflict", self.submit)
        self.assertEqual(self.submit(2).version_id, latest.pk)

    def test_other_template_remains_editable(self):
        self.submit()
        other = create_template(self.draft, actor=self.actor)
        next_version = revise_template(other.template_id, self.draft, expected_number=1, actor=self.actor)
        submit_template(other.template_id, number=next_version.number, actor=self.actor, reference="另一模板")
        self.assertEqual(TemplateReview.objects.filter(status="pending").count(), 2)

    def test_strict_target_and_submission_evidence(self):
        for invalid in (True, 1.0, 0, -1, "1", None, 2**80):
            self.assert_error("template_conflict", self.submit, invalid)
        for key in (uuid4(), str(self.key), None):
            self.assert_error("template_not_found", submit_template, key, number=1, actor=self.actor, reference="S")
        for value in (" ", None, 1, "a\x00b"):
            self.assert_error("required", self.submit, reference=value)
        self.assert_error("invalid_actor", self.submit, actor=type(self.actor)())
        self.assertFalse(TemplateReview.objects.exists())

    def test_invalid_content_never_enters_review(self):
        TemplateStep._writer.filter(item__version=self.first).update(standard=" ")
        self.assert_error("template_inconsistent", self.submit)
        self.assertFalse(TemplateReview.objects.exists())

    def test_review_protection_and_database_constraints(self):
        latest = self.edit()
        review = self.submit(2)
        for action in (review.save, review.delete, TemplateReview.objects.create,
                       lambda: TemplateReview.objects.all().update(status="effective")):
            with self.assertRaises(ValidationError):
                action()
        for version, status in ((latest, "rejected"), (self.first, "pending"), (self.first, "invalid")):
            duplicate = TemplateReview(template_id=self.key, version=version, submitted_by=self.actor,
                                       reference="S", status=status)
            with self.assertRaises(IntegrityError), transaction.atomic():
                TemplateReview._writer.bulk_create([duplicate])
        TemplateReview._writer.filter(pk=review.pk).update(status="effective")
        duplicate = TemplateReview(template_id=self.key, version=self.first, submitted_by=self.actor,
                                   reference="S", status="effective")
        with self.assertRaises(IntegrityError), transaction.atomic():
            TemplateReview._writer.bulk_create([duplicate])


class DecisionTests(ReviewFixture, TestCase):
    def pending_after_approval(self):
        old = self.submit()
        self.resolve()
        copy_template_draft(self.key, number=1, actor=self.actor, reason="新增依据")
        new = self.submit(2)
        self.assertEqual(new.baseline_id, self.first.pk)
        return old, new

    def test_same_actor_approval(self):
        review = self.submit()
        decision = self.resolve()
        review.refresh_from_db()
        self.assertEqual((review.status, decision.review.status), ("effective", "effective"))
        self.assertEqual((self.first.created_by, review.submitted_by, decision.actor), (self.actor,) * 3)
        self.assertEqual((decision.reason, decision.reference), ("已逐项核对", "决定依据"))
        self.assertTrue(timezone.is_aware(decision.decided_at))
        self.assert_error("template_conflict", self.resolve)
        self.assert_error("template_conflict", self.resolve, passed=False)
        self.assert_error("template_conflict", self.edit)
        self.assertEqual(TemplateDecision.objects.count(), 1)

    def test_other_actors_and_protected_decision(self):
        author = self.actor
        submitter = type(author).objects.create_user(username="submitter")
        engineer = type(author).objects.create_user(username="engineer")
        review = self.submit(actor=submitter)
        decision = self.resolve(passed=False, actor=engineer)
        self.assertEqual((review.submitted_by, decision.actor), (submitter, engineer))
        self.assertEqual(decision.review.status, "rejected")
        self.assert_error("template_conflict", self.submit)
        self.assert_error("template_conflict", self.edit)
        for action in (decision.save, decision.delete, TemplateDecision.objects.all().delete,
                       lambda: TemplateDecision.objects.all().update(passed=True)):
            with self.assertRaises(ValidationError):
                action()
        decision.pk = None
        with self.assertRaises(IntegrityError), transaction.atomic():
            TemplateDecision._writer.bulk_create([decision])

    def test_invalid_decision_never_consumes_review(self):
        self.assert_error("template_conflict", self.resolve)
        review = self.submit()
        for number in (None, True, 1.0, "1", 0, 2):
            self.assert_error("template_conflict", self.resolve, number)
        for value in (1, 0, "False", None):
            self.assert_error("invalid_decision", self.resolve, passed=value)
        for field in ("reason", "reference"):
            for value in ("　", None, 1, "x\x00y"):
                self.assert_error("required", self.resolve, **{field: value})
        self.assert_error("invalid_actor", self.resolve, actor=type(self.actor)())
        self.assertFalse(TemplateDecision.objects.exists())
        review.refresh_from_db()
        self.assertEqual(review.status, "pending")

    def test_replace_once_and_preserve_original_decision(self):
        old, new = self.pending_after_approval()
        self.assert_error("template_conflict", self.resolve, 1, passed=False)
        self.resolve(2)
        old.refresh_from_db()
        new.refresh_from_db()
        self.assertEqual((old.status, new.status), ("superseded", "effective"))
        self.assertTrue(old.decision.passed)
        self.assertTrue(new.decision.passed)

    def test_failed_decision_write_restores_both_versions(self):
        old, new = self.pending_after_approval()
        with patch.object(TemplateDecision._writer, "bulk_create", side_effect=IntegrityError("decision")):
            with self.assertRaises(IntegrityError):
                self.resolve(2)
        old.refresh_from_db()
        new.refresh_from_db()
        self.assertEqual((old.status, new.status), ("effective", "pending"))
        self.assertEqual(TemplateDecision.objects.get().review_id, old.pk)

    def test_stale_baseline_allows_only_rejection(self):
        old, new = self.pending_after_approval()
        TemplateReview._writer.filter(pk=new.pk).update(baseline=None)
        self.assert_error("template_conflict", self.resolve, 2)
        self.resolve(2, passed=False)
        old.refresh_from_db()
        new.refresh_from_db()
        self.assertEqual((old.status, new.status), ("effective", "rejected"))

    def test_only_explicit_rejection_can_release_pending_version_behind_newer_draft(self):
        # Reproduce the state left by a pre-0005 editor that ignored the freeze.
        latest = self.edit()
        pending = TemplateReview(template_id=self.key, version=self.first,
                                 submitted_by=self.actor, reference="旧版送审")
        TemplateReview._writer.bulk_create([pending])
        self.assert_error("template_conflict", self.submit, 2)
        self.assert_error("template_conflict", self.edit, 2)
        self.assert_error("template_conflict", self.resolve, 1)
        for number in (2, True, 1.0, "1", None, 2**80):
            self.assert_error("template_conflict", self.resolve, number, passed=False)
        self.assertFalse(TemplateDecision.objects.exists())

        decision = self.resolve(1, passed=False, reason="旧进程已另存新版")
        self.assertEqual(decision.review_id, pending.pk)
        self.assertEqual(template_status(self.key, number=1).status, "rejected")
        self.assertEqual(read_template(self.key).number, latest.number)
        self.assertIsNone(effective_template(self.key))
        self.submit(2)
        self.assert_error("template_conflict", self.resolve, 1, passed=False)
        self.assertEqual(template_status(self.key, number=2).status, "pending")

    def test_self_referencing_baseline_can_be_rejected_and_copied(self):
        old, new = self.pending_after_approval()
        TemplateReview._writer.filter(pk=new.pk).update(baseline_id=new.version_id)
        self.assert_error("template_inconsistent", self.resolve, 2)
        self.assert_error("template_conflict", self.edit, 2)
        self.resolve(2, passed=False, reason="送审基准指向自身")
        trail = template_status(self.key, number=2)
        self.assertEqual((trail.status, trail.submission.baseline_number), ("rejected", 2))
        self.assertEqual(trail.decision.reason, "送审基准指向自身")
        fresh = copy_template_draft(self.key, number=2, actor=self.actor, reason="重新核实")
        self.assertEqual(fresh.number, 3)
        self.assertEqual(self.submit(3).baseline_id, old.version_id)
        self.assertEqual(effective_template(self.key).number, 1)

    def test_rejection_keeps_damaged_submission_reference_visible(self):
        review = self.submit()
        TemplateReview._writer.filter(pk=review.pk).update(reference="")
        self.assert_error("template_inconsistent", self.resolve)
        self.resolve(passed=False, reason="缺送审依据")
        trail = template_status(self.key, number=1)
        self.assertEqual((trail.submission.reference, trail.decision.reason), ("", "缺送审依据"))
        fresh = copy_template_draft(self.key, number=1, actor=self.actor, reason="补证重送")
        self.assertEqual(fresh.number, 2)
        self.assertIsNone(effective_template(self.key))

    def test_damaged_source_allows_only_rejection(self):
        review = self.submit()
        CatalogDecision._writer.filter(review=self.first.review, stage="business").update(reference="")
        self.assert_error("template_inconsistent", self.resolve)
        self.resolve(passed=False)
        review.refresh_from_db()
        self.assertEqual(review.status, "rejected")

    def test_approval_rechecks_submission_and_current_decision(self):
        old, new = self.pending_after_approval()
        row = TemplateReview._writer.filter(pk=new.pk)
        row.update(reference="")
        self.assert_error("template_inconsistent", self.resolve, 2)
        row.update(reference="S")
        TemplateDecision._writer.filter(review=old).update(passed=False)
        self.assert_error("template_inconsistent", self.resolve, 2)
        self.assertFalse(TemplateDecision.objects.filter(review=new).exists())

    def test_cross_template_links_cannot_be_decided(self):
        review = self.submit()
        other = create_template(self.draft, actor=self.actor)
        row = TemplateReview._writer.filter(pk=review.pk)
        for bad in ({"baseline": other}, {"baseline": None, "template_id": other.template_id}):
            row.update(**bad)
            for passed in (False, True):
                self.assert_error("template_inconsistent", self.resolve, passed=passed)
        self.assertFalse(TemplateDecision.objects.exists())


class TemplateHistoryTests(ReviewFixture, TestCase):
    def copy(self, number, **kwargs):
        options = {"actor": self.actor, "reason": " 复核后修订 "} | kwargs
        return copy_template_draft(self.key, number=number, **options)

    def test_deleted_actor_cannot_submit_decide_or_copy(self):
        users = type(self.actor).objects
        stale = users.create_user(username="removed-engineer")
        users.filter(pk=stale.pk).delete()
        self.assert_error("invalid_actor", self.submit, actor=stale)
        self.submit()
        self.assert_error("invalid_actor", self.resolve, actor=stale)
        self.resolve()
        self.assert_error("invalid_actor", self.copy, 1, actor=stale)
        self.assertEqual(TemplateReview.objects.get().submitted_by, self.actor)
        self.assertEqual(TemplateDecision.objects.get().actor, self.actor)
        self.assertEqual(self.first.template.versions.count(), 1)

    def test_copy_records_new_save_time_without_rewriting_source(self):
        saved_at = datetime(2026, 12, 17, 8, tzinfo=UTC)
        copied_at = datetime(2026, 12, 17, 9, tzinfo=UTC)
        with patch.object(timezone, "now", return_value=saved_at):
            self.edit()
            self.submit(2)
            self.resolve(2, passed=False)
        with patch.object(timezone, "now", return_value=copied_at):
            self.copy(2)
        self.assertEqual(read_template(self.key, number=2).created_at, saved_at)
        self.assertEqual(read_template(self.key, number=3).created_at, copied_at)

    def test_reject_copy_edit_replace(self):
        self.assertIsNone(effective_template(self.key))
        self.submit()
        self.resolve()
        self.copy(1)
        self.submit(2)
        self.resolve(2, passed=False, reason="补充验收依据")
        self.assertEqual(effective_template(self.key).number, 1)
        second = read_template(self.key, number=2)
        author = type(self.actor).objects.create_user(username="new-editor")
        third = self.copy(2, actor=author, reason=" 修订验收 ")
        copy = read_template(self.key)
        self.assertEqual(copy.number, 3)
        self.assertEqual(copy.created_by_id, author.pk)
        self.assertEqual(copy.created_at, third.created_at)
        self.assertEqual(copy.prepared, replace(second.prepared, draft=replace(second.prepared.draft, reason="修订验收")))
        self.assertIsNone(template_status(self.key, number=3).submission)
        fourth = self.edit(3)
        self.assert_error("template_conflict", self.submit, 3)
        self.submit(4)
        self.assert_error("template_conflict", self.resolve, 2)
        self.assertEqual(effective_template(self.key).number, 1)
        self.assertEqual(read_template(self.key).number, 4)
        self.resolve(4)
        self.assertEqual(effective_template(self.key).number, fourth.number)
        states = [template_status(self.key, number=n) for n in range(1, 5)]
        self.assertEqual([s.status for s in states], ["superseded", "rejected", "draft", "effective"])
        self.assertEqual(states[1].decision.reason, "补充验收依据")
        self.assertEqual(states[2].created_by_id, author.pk)
        self.assertEqual(states[3].submission.baseline_number, 1)
        self.assertEqual(read_template(self.key, number=2), second)

    def test_distinct_actions_and_read_only_queries(self):
        submitter = type(self.actor).objects.create_user(username="sender")
        engineer = type(self.actor).objects.create_user(username="approver")
        self.assertEqual(template_status(self.key, number=1).status, "draft")
        submitted = self.submit(actor=submitter)
        pending = template_status(self.key, number=1)
        self.assertIsNone(pending.decision)
        self.assertEqual(pending.status, "pending")
        self.assertIsNone(effective_template(self.key))
        result = self.resolve(actor=engineer)
        with CaptureQueriesContext(connection) as queries:
            status = template_status(self.key, number=1)
            content = effective_template(self.key)
        self.assertTrue(all(q["sql"].lstrip().upper().startswith("SELECT") for q in queries))
        self.assertEqual((status.template_id, status.number), (self.key, 1))
        self.assertEqual((status.created_by_id, status.created_at), (self.actor.pk, self.first.created_at))
        self.assertEqual((status.submission.actor_id, status.submission.at), (submitter.pk, submitted.submitted_at))
        self.assertEqual(status.submission.reference, "送审记录")
        self.assertIsNone(status.submission.baseline_number)
        self.assertEqual((status.decision.actor_id, status.decision.at), (engineer.pk, result.decided_at))
        self.assertEqual((status.decision.reference, status.decision.reason), ("决定依据", "已逐项核对"))
        self.assertTrue(status.decision.passed)
        self.assertEqual(content, read_template(self.key, number=1))
        with self.assertRaises(FrozenInstanceError):
            status.decision.passed = False

    def test_only_latest_terminal_version_can_be_copied(self):
        self.assert_error("template_conflict", self.copy, 1)
        self.submit()
        self.assert_error("template_conflict", self.copy, 1)
        self.resolve(passed=False)
        self.assertIsNone(effective_template(self.key))
        self.assert_error("invalid_actor", self.copy, 1, actor=type(self.actor)())
        self.assert_error("required", self.copy, 1, reason=" ")
        for invalid in (True, 1.0, None, "1"):
            self.assert_error("template_conflict", self.copy, invalid)
        self.copy(1)
        self.assert_error("template_conflict", self.copy, 1)
        self.assert_error("template_conflict", self.copy, 2)

    def test_missing_target_is_not_an_empty_effective_result(self):
        for key in (uuid4(), None, str(self.key)):
            self.assert_error("template_not_found", effective_template, key)
            self.assert_error("template_not_found", template_status, key, number=1)
        for invalid in (None, 0, True, "1", 1.0, 2, 2**90):
            self.assert_error("template_not_found", template_status, self.key, number=invalid)

    def test_missing_or_contradictory_decision_blocks_reuse(self):
        review = self.submit()
        self.resolve()
        row = TemplateDecision._writer.filter(review=review)
        row.update(passed=False)
        self.assert_error("template_inconsistent", effective_template, self.key)
        self.assert_error("template_inconsistent", template_status, self.key, number=1)
        self.assert_error("template_inconsistent", self.copy, 1)
        row.delete()
        self.assert_error("template_inconsistent", effective_template, self.key)
        self.assert_error("template_inconsistent", template_status, self.key, number=1)
        self.assert_error("template_inconsistent", self.copy, 1)

    def test_damaged_source_blocks_copy_even_after_rejection(self):
        self.submit()
        TemplateStep._writer.filter(item__version=self.first).update(action="")
        self.resolve(passed=False)
        self.assertEqual(template_status(self.key, number=1).status, "rejected")
        self.assert_error("template_inconsistent", self.copy, 1)
        self.assertEqual(self.first.template.versions.count(), 1)

    def test_approved_baseline_must_be_the_previous_approval(self):
        self.submit()
        self.resolve()
        rejected = self.copy(1)
        self.submit(2)
        self.resolve(2, passed=False)
        self.copy(2)
        third = self.submit(3)
        self.resolve(3)
        self.assertEqual(template_status(self.key, number=3).submission.baseline_number, 1)

        for baseline in (rejected, None):
            with self.subTest(baseline=baseline):
                TemplateReview._writer.filter(pk=third.pk).update(baseline=baseline)
                self.assert_error("template_inconsistent", template_status, self.key, number=3)
                self.assert_error("template_inconsistent", effective_template, self.key)
                self.assert_error("template_inconsistent", self.copy, 3)
                self.assertEqual(template_status(self.key, number=2).status, "rejected")
                self.assertEqual(self.first.template.versions.count(), 3)

    def test_broken_superseded_link_blocks_replacement_but_not_rejection(self):
        self.submit()
        self.resolve()
        self.copy(1)
        second = self.submit(2)
        self.resolve(2)
        self.copy(2)
        self.submit(3)
        self.resolve(3)
        self.copy(3)
        pending = self.submit(4)
        TemplateReview._writer.filter(pk=second.pk).update(baseline=None)

        self.assert_error("template_inconsistent", self.resolve, 4)
        self.assert_error("template_inconsistent", effective_template, self.key)
        self.assert_error("template_inconsistent", template_status, self.key, number=2)
        self.assertEqual(template_status(self.key, number=1).status, "superseded")
        self.assertFalse(TemplateDecision.objects.filter(review=pending).exists())
        self.resolve(4, passed=False)
        self.assertEqual(template_status(self.key, number=4).status, "rejected")
        self.assertEqual(TemplateReview.objects.get(status="effective").version.number, 3)

    def test_cross_template_approval_cannot_be_read(self):
        review = self.submit()
        self.resolve()
        other = create_template(self.draft, actor=self.actor)
        TemplateReview._writer.filter(pk=review.pk).update(template_id=other.template_id)
        for key in (self.key, other.template_id):
            self.assert_error("template_inconsistent", effective_template, key)
        self.assert_error("template_inconsistent", template_status, self.key, number=1)
        self.assert_error("template_inconsistent", self.copy, 1)
