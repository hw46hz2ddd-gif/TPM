from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.utils import timezone

from apps.maintenance.catalog_adjudication import record_adjudication
from apps.maintenance.catalog_history import review_cases
from apps.maintenance.catalog_reviews import approved_evidence
from apps.maintenance.models import CatalogAdjudication, CatalogDecision, CatalogReview
from apps.maintenance.tests.test_catalog_history import HistoryFixture


class AdjudicationTests(HistoryFixture, TestCase):
    def finding(self, review, key, outcome, **kwargs):
        options = dict(actor=self.actor, reason="已核对行号", reference="E1")
        return record_adjudication(review.pk, case_key=key, outcome=outcome, **(options | kwargs))

    def group(self):
        old = self.catalog(("A2", "检查油位"), ("A1", "检查油位"))
        self.approve(old)
        review = self.start(self.catalog(("B2", "检查油位"), ("B1", "检查油位")))
        group, = review_cases(review.pk)
        return review, group, old

    def revision(self):
        self.approve(self.catalog(("M1", "清洁")))
        review = self.start(self.catalog(("m1", "更换")))
        case, = review_cases(review.pk)
        return review, case

    def test_group_clearance(self):
        review, group, old = self.group()
        self.assert_error("identity_unresolved", self.decide, review)
        row = self.finding(review, group.key, "independent")
        self.assertEqual(row.sources, {
            "before": [old.items.get(task_id=key).pk for key in ("A1", "A2")],
            "after": [review.version.items.get(task_id=key).pk for key in ("B1", "B2")],
        })
        self.assertFalse(review.decisions.exists())
        self.assertIsNone(approved_evidence(review.version_id))
        self.decide(review)
        self.assertIsNone(approved_evidence(review.version_id))
        self.decide(review, "business")
        self.assertIsNotNone(approved_evidence(review.version_id))

    def test_returning_id_needs_both_findings(self):
        self.approve(self.catalog(("M1", "清洁")))
        self.approve(self.catalog(("A1", "检查油位")))
        review = self.start(self.catalog(("M1", "检查油位")))
        same, group = review_cases(review.pk)
        self.finding(review, same.key, "same_task")
        self.assert_error("identity_unresolved", self.decide, review)
        self.finding(review, group.key, "independent")
        self.decide(review)
        self.decide(review, "business")
        self.assertIsNotNone(approved_evidence(review.version_id))

    def test_confirmed_pair_rejects(self):
        review, group, old = self.group()
        pair = (old.items.get(task_id="A2").pk, review.version.items.get(task_id="B1").pk)
        row = self.finding(review, group.key, "renumbered", pairs=(pair,))
        row.refresh_from_db()
        self.assertEqual(row.pairs, [list(pair)])
        self.assertTrue(timezone.is_aware(row.decided_at))
        self.assertEqual(row.review.status, "rejected")
        decision = review.decisions.get()
        self.assertEqual((decision.stage, decision.passed, decision.actor, decision.reason, decision.reference),
                         ("engineering", False, self.actor, "已核对行号", "E1"))
        self.assert_error("review_conflict", self.decide, review, "business")
        self.assert_error("correction_required", self.start, review.version, 1)
        self.assertIsNone(approved_evidence(review.version_id))

    def test_same_id_reused(self):
        review, case = self.revision()
        row = self.finding(review, case.key, "reused")
        self.assertEqual(row.review.status, "rejected")
        self.assert_error("correction_required", self.start, review.version, 1)
        self.assert_error("review_conflict", self.finding, review, case.key, "same_task")

    def test_manual_conflict(self):
        old = self.catalog(("A1", "清洁滤网"))
        self.approve(old)
        newer = self.catalog(("a1", "清洁滤网"), ("Stable", "检查"))
        self.approve(newer)
        review = self.start(self.catalog(("B1", "清理过滤网")))
        self.assertEqual(review_cases(review.pk), ())
        before, after = newer.items.get(task_id="a1").pk, review.version.items.get(task_id="B1").pk
        for outcome, pair in (("renumbered", (old.items.get(task_id="A1").pk, after)),
                              ("renumbered", (before, before)), ("reused", (before, after)),
                              ("independent", (before, after)), ("renumbered", (before, -1))):
            with self.subTest(outcome=outcome, pair=pair), self.assertRaises(ValidationError):
                self.finding(review, None, outcome, pairs=(pair,))
        self.assertFalse(review.adjudications.exists())
        manual = self.finding(review, None, "renumbered", pairs=((before, after),))
        self.assertEqual((manual.kind, manual.review.status), ("manual", "rejected"))
        self.assert_error("correction_required", self.start, review.version, 1)
        corrected = self.start(self.catalog(("B1", "清理过滤网"), ("C1", "观察电机")))
        self.assertFalse(corrected.adjudications.exists())
        self.assertEqual(corrected.status, "pending")

    def test_manual_reuse_unchanged_description(self):
        old = self.catalog(("A", "紧固"))
        self.approve(old)
        review = self.start(self.catalog(("a", "紧固"), ("B", "巡查")))
        pair = (old.items.get(task_id="A").pk, review.version.items.get(task_id="a").pk)
        row = self.finding(review, None, "reused", pairs=(pair,))
        self.assertEqual((row.kind, row.review.status), ("manual", "rejected"))

    def test_invalid_and_stale_findings(self):
        review, group, old = self.group()
        a, b = group.before[0].id, group.after[0].id
        wrong = old.items.get(task_id="O-1").pk
        for kwargs in (dict(reason=" "), dict(reference=" "), dict(actor=get_user_model()()),
                       dict(pairs=((a, b),))):
            with self.assertRaises(ValidationError):
                self.finding(review, group.key, "independent", **kwargs)
        for pairs in ((), ((wrong, b),), ((a, b), (a, b)), ((b, a),), ((True, b),), ((a,),), None):
            with self.assertRaises(ValidationError):
                self.finding(review, group.key, "renumbered", pairs=pairs)
        for key, outcome in ((None, "renumbered"), ("bad", "renumbered"), (group.key, "reused")):
            with self.assertRaises(ValidationError):
                self.finding(review, key, outcome, pairs=((a, b),))
        self.assertFalse(review.adjudications.exists())
        self.finding(review, group.key, "independent")
        with self.assertRaises(ValidationError):
            self.finding(review, group.key, "independent")
        self.decide(review)
        with self.assertRaises(ValidationError):
            self.finding(review, group.key, "renumbered", pairs=((a, b),))
        self.assertEqual((review.adjudications.count(), review.decisions.count()), (1, 1))

    def test_baseline_change_prevents_finding(self):
        review, case = self.revision()
        self.approve(self.catalog(("N", "巡查")))
        self.assert_error("baseline_changed", self.finding, review, case.key, "same_task")
        self.assertFalse(review.adjudications.exists())

    def test_negative_rollback(self):
        review, case = self.revision()
        with patch("apps.maintenance.catalog_reviews._finish", side_effect=RuntimeError("failed")):
            with self.assertRaises(RuntimeError):
                self.finding(review, case.key, "reused")
        review.refresh_from_db()
        self.assertEqual(review.status, "pending")
        self.assertFalse(review.adjudications.exists() or review.decisions.exists())

    def test_fresh_after_rejection(self):
        review, case = self.revision()
        self.finding(review, case.key, "same_task")
        self.decide(review)
        self.decide(review, "business", False)
        fresh = self.start(review.version, 1)
        self.assert_error("identity_unresolved", self.decide, fresh)
        with self.assertRaises(ValidationError):
            self.finding(fresh, case.key, "same_task")
        self.assertTrue(review.adjudications.exists())
        self.assertFalse(fresh.adjudications.exists())

    def test_business_rechecks_sources(self):
        review, case = self.revision()
        row = self.finding(review, case.key, "same_task")
        self.decide(review)
        CatalogAdjudication._writer.filter(pk=row.pk).update(sources={"before": [], "after": []})
        self.assert_error("catalog_inconsistent", self.decide, review, "business")
        self.assertEqual(review.decisions.count(), 1)

    def test_missing_engineering_reference_blocks_business(self):
        review = self.start(self.catalog(("N", "观察")))
        self.decide(review)
        CatalogDecision._writer.filter(review=review).update(reference=" ")
        self.assert_error("catalog_inconsistent", self.decide, review, "business")

    def test_frozen_evidence_after_later_approval(self):
        review, case = self.revision()
        row = self.finding(review, case.key, "same_task")
        self.decide(review)
        self.decide(review, "business")
        pair = approved_evidence(review.version_id)
        self.assertIsNotNone(pair)
        self.approve(self.catalog(("M1", "更换"), ("N", "观察")))
        self.assertEqual(approved_evidence(review.version_id), pair)
        CatalogAdjudication._writer.filter(pk=row.pk).update(reason="")
        self.assertIsNone(approved_evidence(review.version_id))
        self.assert_error("catalog_inconsistent", self.start, self.catalog(("D", "巡查")))

    def test_lost_boundary_hides_no_findings(self):
        self.approve(self.catalog(("X", "清洁")))
        version = self.catalog(("N", "检查"))
        self.approve(version)
        CatalogReview._writer.filter(version=version).update(baseline=None)
        self.assertIsNone(approved_evidence(version.pk))

    def test_append_only(self):
        review, case = self.revision()
        engineer = get_user_model().objects.create_user(username="engineer")
        row = self.finding(review, case.key, "same_task", actor=engineer)
        with self.assertRaises(ProtectedError):
            engineer.delete()
        for write in (row.save, row.delete, lambda: review.adjudications.update(reason="new"),
                      lambda: review.adjudications.all().delete()):
            with self.assertRaises(ValidationError):
                write()
        row.pk = None
        with self.assertRaises(IntegrityError), transaction.atomic():
            CatalogAdjudication._writer.bulk_create([row])
