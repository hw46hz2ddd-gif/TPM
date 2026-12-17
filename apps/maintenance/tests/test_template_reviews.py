from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.maintenance.models import TemplateDecision, TemplateReview, TemplateStep
from apps.maintenance.template_reviews import submit_template
from apps.maintenance.template_versions import create_template, revise_template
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
