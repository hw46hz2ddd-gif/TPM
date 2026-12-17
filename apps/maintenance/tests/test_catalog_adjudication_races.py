from unittest import skipUnless

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TransactionTestCase

from apps.maintenance.catalog_adjudication import record_adjudication
from apps.maintenance.catalog_history import review_cases
from apps.maintenance.catalog_reviews import approved_evidence
from apps.maintenance.models import CatalogReview
from apps.maintenance.tests.catalog_fixtures import race
from apps.maintenance.tests.test_catalog_history import HistoryFixture


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrency")
class AdjudicationRaces(HistoryFixture, TransactionTestCase):
    @staticmethod
    def attempt(action, success):
        try:
            action()
        except ValidationError as error:
            return error.code
        return success

    def test_first_approval_race(self):
        first = self.start(self.catalog(("A1", "清洁")))
        second = self.start(self.catalog(("A1", "更换")))
        self.decide(first)
        self.decide(second)

        def approve(review):
            return self.attempt(lambda: self.decide(review, "business"), "approved")

        results = race(lambda: approve(first), lambda: approve(second))
        self.assertCountEqual(results, ["approved", "baseline_changed"])
        self.assertEqual(CatalogReview.objects.filter(status="approved").count(), 1)
        winner = (first, second)[results.index("approved")]
        loser = (first, second)[results.index("baseline_changed")]
        self.assertEqual(loser.decisions.count(), 1)
        self.decide(loser, "business", False)
        fresh = self.start(loser.version, 1)
        self.assertEqual(review_cases(fresh.pk)[0].before[0].version.id, winner.version_id)
        self.assertIsNotNone(approved_evidence(winner.version_id))

    def revision(self):
        self.approve(self.catalog(("A1", "清洁")))
        review = self.start(self.catalog(("A1", "更换")))
        case, = review_cases(review.pk)

        def finding(outcome):
            return self.attempt(lambda: record_adjudication(
                review.pk, case_key=case.key, outcome=outcome,
                actor=self.actor, reason="工程确认", reference="R",
            ), outcome)

        return review, finding

    def test_opposite_findings(self):
        review, finding = self.revision()
        results = race(lambda: finding("same_task"), lambda: finding("reused"))
        review.refresh_from_db()
        outcome = review.adjudications.get().outcome
        if outcome == "reused":
            self.assertCountEqual(results, ["review_conflict", "reused"])
            self.assertEqual(review.status, "rejected")
            self.assertFalse(review.decisions.get().passed)
        else:
            self.assertCountEqual(results, ["same_task", "duplicate_finding"])
            self.assertEqual(review.status, "pending")
            self.assertFalse(review.decisions.exists())

    def test_finding_vs_engineering(self):
        review, finding = self.revision()
        result, decision = race(
            lambda: finding("same_task"),
            lambda: self.attempt(lambda: self.decide(review), "passed"),
        )
        self.assertEqual(result, "same_task")
        row = review.adjudications.get()
        if decision == "identity_unresolved":
            self.assertFalse(review.decisions.exists())
            self.decide(review)
        else:
            self.assertEqual(decision, "passed")
        self.assertTrue(review.decisions.get().passed)
        self.assertLessEqual(row.decided_at, review.decisions.get().decided_at)
