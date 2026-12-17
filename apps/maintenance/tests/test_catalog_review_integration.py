from dataclasses import replace
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.utils import timezone

from apps.maintenance.catalog_reviews import approved_evidence
from apps.maintenance.catalog_versions import register_catalog
from apps.maintenance.models import CatalogDecision, CatalogReview
from apps.maintenance.template_validation import (
    TemplateReference,
    TemplateSelection,
    ValidationFailure,
    validate_template,
)
from apps.maintenance.tests.catalog_fixtures import catalog_bytes
from apps.maintenance.tests.test_catalog_reviews import ReviewFixture


class CatalogReviewIntegrationTests(ReviewFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.first = self.start()
        self.decide(self.eng)
        self.decide(replace(self.biz, passed=False), "缺依据")
        self.second = self.start(1)
        self.eng2 = replace(self.eng, round_no=2, reference="E2")
        self.biz2 = replace(self.biz, round_no=2, reference="B2")

    def test_only_current_pair_validates_the_exact_workbook(self):
        self.assertIsNone(approved_evidence(self.version.pk))
        self.decide(self.eng2)
        self.assertIsNone(approved_evidence(self.version.pk))
        self.decide(self.biz2)
        pair = approved_evidence(self.version.pk)
        self.assertEqual(pair, (self.eng2, self.biz2))
        args = dict(filename="a.xlsx", engineering=pair[0], business=pair[1],
                    references=(TemplateReference(self.key, "001"),))
        changed = catalog_bytes(description="复查")
        with self.assertNumQueries(0):
            self.assertIsInstance(validate_template(self.data, **args), TemplateSelection)
            self.assertIsInstance(validate_template(changed, **args), ValidationFailure)
        other = register_catalog(changed, filename="a.xlsx", source_ref="S3", actor=self.author)
        self.assertIsNone(approved_evidence(other.pk))
        self.assertIsNone(approved_evidence(uuid4()))
        self.assertEqual(approved_evidence(self.version.pk), pair)

    def test_incomplete_history_returns_none(self):
        self.decide(self.eng2)
        # Inject invalid terminal data directly, never through a public service.
        CatalogReview._writer.filter(pk=self.second.pk).update(status="approved")
        self.assertIsNone(approved_evidence(self.version.pk))
        decision = CatalogDecision(review=self.second, stage="business", passed=False,
                                   actor=self.reviewer, reason="不同意", reference="B2")
        CatalogDecision._writer.bulk_create([decision])
        self.assertIsNone(approved_evidence(self.version.pk))
        for reference, reason in (("  ", "同意"), ("B2", "  ")):
            CatalogDecision._writer.filter(pk=decision.pk).update(passed=True, reference=reference, reason=reason)
            self.assertIsNone(approved_evidence(self.version.pk))

    def test_never_falls_back_to_older_approval(self):
        self.decide(self.eng2)
        self.decide(self.biz2)
        self.assertIsNotNone(approved_evidence(self.version.pk))
        CatalogReview._writer.bulk_create([
            CatalogReview(version=self.version, round_no=3, submitted_by=self.author, reference="S3")
        ])
        self.assertIsNone(approved_evidence(self.version.pk))

    def test_history_protection(self):
        decision = self.first.decisions.get(stage="business")
        self.assertTrue(timezone.is_aware(decision.decided_at))
        self.assertEqual((decision.actor, decision.reason), (self.reviewer, "缺依据"))
        original_time = decision.decided_at
        for actor in (self.author, self.engineer, self.reviewer):
            with self.assertRaises(ProtectedError):
                actor.delete()
        for obj, field in ((self.first, "status"), (decision, "reason")):
            qs = type(obj).objects.filter(pk=obj.pk)
            for change in (obj.save, obj.delete, qs.delete, lambda: qs.update(**{field: "changed"}),
                           lambda: qs.bulk_update([obj], [field])):
                with self.assertRaises(ValidationError):
                    change()
        with self.assertRaises(ValidationError):
            self.second.decisions.add(decision)
        decision.refresh_from_db()
        self.assertEqual((decision.actor, decision.reason, decision.decided_at, decision.review_id),
                         (self.reviewer, "缺依据", original_time, self.first.pk))
