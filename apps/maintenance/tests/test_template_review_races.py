from unittest import skipUnless

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TransactionTestCase

from apps.maintenance.models import TemplateDecision, TemplateReview
from apps.maintenance.template_reviews import copy_template_draft, effective_template, template_status
from apps.maintenance.template_versions import read_template
from apps.maintenance.tests.catalog_fixtures import race
from apps.maintenance.tests.test_template_reviews import ReviewFixture


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrency")
class TemplateReviewRaces(ReviewFixture, TransactionTestCase):
    @staticmethod
    def attempt(action):
        try:
            action()
        except ValidationError as error:
            return error.code
        return "saved"

    def test_submit_vs_edit(self):
        outcomes = race(lambda: self.attempt(self.submit), lambda: self.attempt(self.edit))
        self.assertCountEqual(outcomes, ["saved", "template_conflict"])
        submitted = outcomes[0] == "saved"
        self.assertEqual(read_template(self.key).number, 1 if submitted else 2)
        self.assertEqual(template_status(self.key, number=1).status, "pending" if submitted else "draft")
        self.assertEqual(TemplateReview.objects.count(), int(submitted))
        self.assertFalse(TemplateDecision.objects.exists())
        self.assertIsNone(effective_template(self.key))

    def compete(self, second_passed):
        self.submit()
        self.resolve()
        copy_template_draft(self.key, number=1, actor=self.actor, reason="新稿")
        review = self.submit(2)
        # Distinct accounts ensure the template lock decides this race.
        other = type(self.actor).objects.create_user(username="second-reviewer")
        outcomes = race(
            lambda: self.attempt(lambda: self.resolve(2, reference="甲")),
            lambda: self.attempt(lambda: self.resolve(2, actor=other, passed=second_passed, reference="乙")),
        )
        self.assertCountEqual(outcomes, ["saved", "template_conflict"])
        winner = outcomes.index("saved")
        approved = (True, second_passed)[winner]
        decision = TemplateDecision.objects.get(review=review)
        self.assertEqual(decision.actor, (self.actor, other)[winner])
        self.assertEqual((decision.passed, decision.reference), (approved, ("甲", "乙")[winner]))
        self.assertEqual(TemplateDecision.objects.count(), 2)
        self.assertEqual(TemplateReview.objects.filter(status="effective").count(), 1)
        self.assertFalse(TemplateReview.objects.filter(status="pending").exists())
        self.assertEqual(effective_template(self.key).number, 2 if approved else 1)
        self.assertEqual(template_status(self.key, number=1).status, "superseded" if approved else "effective")
        self.assertEqual(template_status(self.key, number=2).status, "effective" if approved else "rejected")

    def test_approve_vs_reject(self):
        self.compete(False)

    def test_duplicate_approval(self):
        self.compete(True)
