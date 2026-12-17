from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.maintenance.catalog_history import review_cases
from apps.maintenance.catalog_reviews import approved_evidence, record_decision, start_review
from apps.maintenance.catalog_versions import register_catalog
from apps.maintenance.models import CatalogDecision, CatalogReview
from apps.maintenance.template_validation import CatalogIdentity, ReviewEvidence
from apps.maintenance.tests.test_catalog_comparison import workbook_bytes


class HistoryFixture:
    def setUp(self):
        super().setUp()
        self.actor = get_user_model().objects.create_user(username="reviewer")

    def catalog(self, *rows):
        data = workbook_bytes([(key, desc, "Operator") for key, desc in rows])
        return register_catalog(data, filename="test.xlsx", source_ref="static", actor=self.actor)

    def start(self, version, previous=0):
        return start_review(version.pk, expected_last_round=previous, actor=self.actor, reference="submitted")

    def decide(self, review, stage="engineering", passed=True):
        version = review.version
        identity = CatalogIdentity(version.sha256, version.parser_version)
        evidence = ReviewEvidence(stage, identity, review.round_no, passed, "evidence")
        return record_decision(version.pk, evidence=evidence, actor=self.actor, reason="checked")

    def approve(self, version):
        review = self.start(version)
        self.decide(review)
        return self.decide(review, "business")

    def legacy(self, version, approved=True):
        status = "approved" if approved else "pending"
        review = CatalogReview(version=version, round_no=1, submitted_by=self.actor, reference="old", status=status)
        CatalogReview._writer.bulk_create([review])
        if approved:
            CatalogDecision._writer.bulk_create([
                CatalogDecision(review=review, stage=stage, passed=True, actor=self.actor,
                                reason="old", reference="old") for stage in ("engineering", "business")
            ])
        return review

    def assert_error(self, code, action, *args, **kwargs):
        with self.assertRaises(ValidationError) as raised:
            action(*args, **kwargs)
        self.assertEqual(raised.exception.code, code)


class HistoryTests(HistoryFixture, TestCase):
    def test_stale_round(self):
        early = self.start(self.catalog(("X", "清洁")))
        late = self.start(self.catalog(("Y", "润滑")))
        self.decide(late)
        approved = self.approve(self.catalog(("Z", "维护")))
        for review, stage in ((early, "engineering"), (late, "business")):
            self.assert_error("baseline_changed", self.decide, review, stage)
            self.decide(review, stage, False)
            self.assertEqual(self.start(review.version, 1).baseline_id, approved.pk)

    def test_approval_order_and_gap(self):
        last = self.catalog(("M1", "润滑"))
        self.legacy(self.catalog(("M1", "清洁")))
        self.legacy(last)
        newest = self.legacy(self.catalog(("A1", "观察")))
        self.decide(self.start(self.catalog(("M1", "巡查"))), passed=False)
        self.start(self.catalog(("M1", "维护")))
        review = self.start(self.catalog(("m1", "润滑")))
        self.assertEqual(review.baseline_id, newest.decisions.get(stage="business").pk)
        self.assertEqual(review.identity_rule, 1)
        case, = review_cases(review.pk)
        self.assertEqual(case.before[0].item.description_cn, "润滑")
        self.assertEqual(case.reasons, ("returned",))
        self.assert_error("identity_unresolved", self.decide, review)
        self.assertFalse(review.decisions.exists())

    def test_first_and_legacy_rounds(self):
        first = self.start(self.catalog(("T1", "巡查")))
        self.assertIsNone(first.baseline_id)
        self.assertEqual(first.identity_rule, 1)
        old = self.legacy(self.catalog(("M1", "检查")))
        self.assertIsNotNone(approved_evidence(old.version_id))
        pending = self.legacy(self.catalog(("N", "清洁")), approved=False)
        self.assert_error("legacy_review", self.decide, pending)
        self.decide(pending, passed=False)
        self.assertEqual(self.start(pending.version, 1).identity_rule, 1)

    def test_corrupt_approval(self):
        old = self.legacy(self.catalog(("M1", "检查")))
        version = self.catalog(("N", "清洁"))
        business = CatalogDecision._writer.filter(review=old, stage="business")
        business.update(reference=" ")
        self.assert_error("catalog_inconsistent", self.start, version)
        business.update(reference="ok")
        CatalogReview._writer.bulk_create([
            CatalogReview(version=old.version, round_no=2, submitted_by=self.actor, reference="unexpected")
        ])
        self.assert_error("catalog_inconsistent", self.start, version)
        self.assertFalse(version.reviews.exists())

    def test_approved_without_business_evidence_is_not_empty_history(self):
        old = self.legacy(self.catalog(("A1", "检查")))
        CatalogDecision._writer.filter(review=old, stage="business").delete()
        self.assert_error("catalog_inconsistent", self.start, self.catalog(("N", "观察")))

    def test_damaged_legacy_approval_cannot_disappear_from_frozen_history(self):
        oldest = self.legacy(self.catalog(("M1", "清洁")))
        self.legacy(self.catalog(("N", "检查")))
        recent = self.catalog(("N", "检查"), ("X", "巡查"))
        self.approve(recent)
        pending = self.start(self.catalog(("M1", "换油")))
        self.assertEqual(review_cases(pending.pk)[0].reasons, ("returned", "description_changed"))
        self.assertIsNotNone(approved_evidence(recent.pk))
        decision = CatalogDecision._writer.filter(review=oldest, stage="business")
        for damage in ("negative", "missing"):
            with self.subTest(damage=damage):
                if damage == "negative":
                    decision.update(passed=False)
                else:
                    decision.delete()
                self.assert_error("catalog_inconsistent", review_cases, pending.pk)
                self.assertIsNone(approved_evidence(recent.pk))

    def test_later_damaged_decision_does_not_invalidate_earlier_approval(self):
        first = self.catalog(("M1", "清洁"))
        self.approve(first)
        second = self.catalog(("N", "检查"))
        self.approve(second)
        earlier = approved_evidence(second.pk)
        self.assertIsNotNone(earlier)
        later = self.approve(self.catalog(("X", "巡查")))
        CatalogDecision._writer.filter(pk=later.pk).update(passed=False)
        self.assertEqual(approved_evidence(second.pk), earlier)
        self.assertIsNone(approved_evidence(later.review.version_id))

    def test_invalid_review_id_cannot_select_a_different_round(self):
        self.approve(self.catalog(("M1", "清洁")))
        review = self.start(self.catalog(("M1", "更换")))
        self.assertEqual(len(review_cases(review.pk)), 1)
        for bad in (review.pk + 0.95, str(review.pk), "bad", True, 2**63, 0, None):
            with self.subTest(review_id=bad):
                self.assert_error("review_conflict", review_cases, bad)
