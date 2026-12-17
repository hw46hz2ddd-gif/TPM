from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.maintenance.models import CatalogDecision, TemplateDecision, TemplateReview, TemplateStep
from apps.maintenance.template_drafts import prepare_draft
from apps.maintenance.template_reviews import decide_template, submit_template
from apps.maintenance.template_versions import _append, create_template, revise_template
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
        # Seed a second draft independently of the later copy service.
        _append(self.first.template, 2, prepare_draft(self.draft), self.actor)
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
