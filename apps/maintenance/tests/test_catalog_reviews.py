from dataclasses import replace
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.maintenance.catalog_reviews import approved_evidence, record_decision, start_review
from apps.maintenance.catalog_versions import register_catalog
from apps.maintenance.models import CatalogDecision, CatalogReview
from apps.maintenance.template_validation import CatalogIdentity, ReviewEvidence
from apps.maintenance.tests.catalog_fixtures import catalog_bytes, race


class ReviewFixture:
    def setUp(self):
        super().setUp()
        self.author, self.engineer, self.reviewer = (
            get_user_model().objects.create_user(username=name) for name in ("author", "engineer", "reviewer")
        )
        self.data = catalog_bytes()
        self.version = register_catalog(self.data, filename="a.xlsx", source_ref="S", actor=self.author)
        self.key = CatalogIdentity(self.version.sha256, self.version.parser_version)
        self.eng = ReviewEvidence("engineering", self.key, 1, True, "E1")
        self.biz = ReviewEvidence("business", self.key, 1, True, "B1")

    def start(self, previous=0):
        return start_review(self.version.pk, expected_last_round=previous, actor=self.author,
                            reference=f"S{previous + 1}")

    def decide(self, evidence, reason="已核对"):
        actor = self.engineer if evidence.stage == "engineering" else self.reviewer
        return record_decision(self.version.pk, actor=actor, evidence=evidence, reason=reason)


class CatalogReviewTests(ReviewFixture, TestCase):
    def test_resubmit_requires_fresh_engineering(self):
        first = self.start()
        self.decide(self.eng)
        self.decide(replace(self.biz, passed=False), "缺依据")
        second = self.start(1)
        first.refresh_from_db()
        self.assertEqual((first.status, second.round_no, second.status), ("rejected", 2, "pending"))
        self.assertEqual(first.decisions.get(stage="business").reason, "缺依据")
        self.assertEqual((second.submitted_by, second.reference), (self.author, "S2"))
        self.assertTrue(timezone.is_aware(second.submitted_at))
        with self.assertRaises(ValidationError) as error:
            self.decide(replace(self.biz, round_no=2, reference="B2"))
        self.assertEqual(error.exception.code, "stage_conflict")
        with self.assertRaises(ValidationError) as error:
            self.decide(self.eng)
        self.assertEqual(error.exception.code, "review_conflict")
        self.assertFalse(second.decisions.exists())

    def test_invalid_submission(self):
        for previous, ref, actor in [(True, "r", self.author), (-1, "r", self.author),
                                     (0, " ", self.author), (0, "r", get_user_model()())]:
            with self.assertRaises(ValidationError):
                start_review(self.version.pk, expected_last_round=previous, actor=actor, reference=ref)
        self.assertFalse(CatalogReview.objects.exists())

    def test_invalid_evidence(self):
        self.start()
        for identity in (replace(self.key, sha256="f" * 64), replace(self.key, parser_version="old")):
            with self.assertRaises(ValidationError) as error:
                self.decide(replace(self.eng, identity=identity))
            self.assertEqual(error.exception.code, "identity_mismatch")
        for changed in (dict(stage="bogus"), dict(round_no=0), dict(round_no=True), dict(round_no=2),
                        dict(passed=1), dict(reference="  "), dict(reference=None)):
            with self.assertRaises(ValidationError):
                self.decide(replace(self.eng, **changed))
        with self.assertRaises(ValidationError):
            self.decide(self.eng, "  ")
        with self.assertRaises(ValidationError):
            record_decision(self.version.pk, actor=get_user_model()(), evidence=self.eng, reason="review")
        self.assertFalse(CatalogDecision.objects.exists())

    def test_rejected_or_approved_is_final(self):
        first = self.start()
        self.decide(replace(self.eng, passed=False))
        with self.assertRaises(ValidationError):
            self.decide(self.biz)
        second = self.start(1)
        self.decide(replace(self.eng, round_no=2))
        with self.assertRaises(ValidationError):
            self.decide(replace(self.eng, round_no=2))
        self.decide(replace(self.biz, round_no=2, passed=False))
        with self.assertRaises(ValidationError):
            self.decide(replace(self.biz, round_no=2))
        third = self.start(2)
        self.decide(replace(self.eng, round_no=3))
        self.decide(replace(self.biz, round_no=3))
        with self.assertRaises(ValidationError):
            self.decide(replace(self.biz, round_no=3, passed=False))
        with self.assertRaises(ValidationError):
            self.start(3)
        for review, status, n in ((first, "rejected", 1), (second, "rejected", 2), (third, "approved", 2)):
            review.refresh_from_db()
            self.assertEqual((review.status, review.decisions.count()), (status, n))

    def test_returned_decision_matches_committed_review_status(self):
        self.start()
        rejected = self.decide(replace(self.eng, passed=False))
        self.start(1)
        waiting = self.decide(replace(self.eng, round_no=2))
        self.assertEqual(waiting.review.status, "pending")
        declined = self.decide(replace(self.biz, round_no=2, passed=False))
        self.start(2)
        self.decide(replace(self.eng, round_no=3))
        approved = self.decide(replace(self.biz, round_no=3))
        for decision, expected in ((rejected, "rejected"), (declined, "rejected"), (approved, "approved")):
            with self.subTest(stage=decision.stage, passed=decision.passed):
                self.assertEqual(CatalogReview.objects.get(pk=decision.review_id).status, expected)
                self.assertEqual(decision.review.status, expected)

    def test_stale_submission(self):
        self.start()
        with self.assertRaises(ValidationError):
            self.start(1)
        self.decide(replace(self.eng, passed=False))
        with self.assertRaises(ValidationError) as error:
            self.start()
        self.assertEqual(error.exception.code, "review_conflict")
        self.assertEqual(CatalogReview.objects.count(), 1)

    def test_pending_constraint(self):
        self.start()
        duplicate = CatalogReview(version=self.version, round_no=2, submitted_by=self.author, reference="S2")
        with self.assertRaises(IntegrityError), transaction.atomic():
            CatalogReview._writer.bulk_create([duplicate])

    def test_transition_failure_rolls_back(self):
        review = self.start()
        self.decide(self.eng)
        with patch("apps.maintenance.catalog_reviews._finish", side_effect=RuntimeError("write failed")):
            with self.assertRaisesRegex(RuntimeError, "write failed"):
                self.decide(self.biz)
        review.refresh_from_db()
        self.assertEqual(review.status, "pending")
        self.assertEqual(review.decisions.get().stage, "engineering")


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrency")
class ConcurrentReviewTests(ReviewFixture, TransactionTestCase):
    @staticmethod
    def try_write(action):
        try:
            action()
        except ValidationError as error:
            return error.code
        return "created"

    def test_concurrent_workers_bound_database_waits(self):
        def read_timeouts():
            with connection.cursor() as cursor:
                cursor.execute("SELECT current_setting('lock_timeout'), current_setting('statement_timeout')")
                return cursor.fetchone()

        self.assertEqual(race(read_timeouts, read_timeouts), [("5s", "10s")] * 2)

    def test_double_submission(self):
        def submit():
            return self.try_write(self.start)

        self.assertCountEqual(race(submit, submit), ["created", "review_conflict"])
        self.assertEqual(CatalogReview.objects.get().status, "pending")

    def test_competing_business_decisions(self):
        review = self.start()
        self.decide(self.eng)
        approve, reject = race(
            lambda: self.try_write(lambda: self.decide(self.biz)),
            lambda: self.try_write(lambda: self.decide(replace(self.biz, passed=False))),
        )
        self.assertCountEqual([approve, reject], ["created", "review_conflict"])
        review.refresh_from_db()
        self.assertEqual(review.decisions.get(stage="business").passed, approve == "created")
        self.assertEqual(review.status, "approved" if approve == "created" else "rejected")
        expected = (self.eng, self.biz) if approve == "created" else None
        self.assertEqual(approved_evidence(self.version.pk), expected)
