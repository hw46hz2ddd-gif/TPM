from dataclasses import FrozenInstanceError, replace
from uuid import uuid4

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.maintenance.asset_maintenance_exemption import read_exemption
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.models import (
    ApplicabilityReview, CatalogItem, ExemptionCounter, ExemptionRecord, PlanItem, TemplateDecision,
)
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.test_asset_plan_applicability import ApplicabilityFixture


class EligibilityTests(ApplicabilityFixture, TestCase):
    def test_missing_draft(self):
        asset = self.make_asset("B")
        with CaptureQueriesContext(connection) as queries:
            result = read_exemption(asset.pk)
        self.assertTrue(all(q["sql"].startswith("SELECT ") for q in queries))
        self.assertEqual((result.draft_number, result.review_number, result.number), (0, 0, 0))
        self.assertEqual(result.blockers, ("draft_required",))
        self.assertFalse(result.can_record)
        self.assert_error("plan_not_found", read_exemption, asset.pk, draft_number=1)
        self.assert_error("asset_not_found", read_exemption, uuid4())
        self.assertFalse(ApplicabilityReview.objects.exists())
        self.assertFalse(ExemptionRecord.objects.exists())
        self.assertFalse(ExemptionCounter.objects.exists())

    def test_operator_only(self):
        self.save(replace(self.choice, item_ids=(self.daily,)), expected_number=1)
        result = read_exemption(self.asset.pk)
        self.assertTrue(result.can_record)
        self.assertEqual((result.draft_number, result.review_number, result.number), (2, 0, 0))
        self.assertEqual((result.excluded, result.current, result.state), ((), None, "unrecorded"))
        self.assertEqual(result.operator_pending[0].source.source.item.task_id, "001")
        with self.assertRaises(FrozenInstanceError):
            result.state = "recorded"
        self.assertIn("old_draft", read_exemption(self.asset.pk, draft_number=1).blockers)
        self.assert_error("plan_not_found", read_exemption, self.asset.pk, draft_number=True)

    def test_mixed_blockers(self):
        self.assertEqual(read_exemption(self.asset.pk).blockers, ("maintenance_pending",))
        other = self.catalog_a.items.get(task_id="O-1")
        CatalogItem._writer.filter(pk=other.pk).update(responsible="maintenance")
        item = replace(self.draft.items[1], catalog_item_id=other.pk)
        choice = self.publish(replace(self.draft, items=(item,)), other.pk)
        self.save(self.both, choice, expected_number=1)
        rows = PlanItem.objects.filter(version__number=2).order_by("position")
        self.review(Judgment(rows.last().pk, "applicable", "手册"), draft_number=2)
        result = read_exemption(self.asset.pk)
        self.assertFalse(result.can_record)
        self.assertEqual(result.blockers, ("maintenance_required", "maintenance_pending"))
        self.assertEqual(result.applicable[0].source.source.item.cadence, "other")
        self.assertEqual([i.plan_item_id for i in result.pending], [rows.first().pk])
        self.assertEqual(len(result.operator_pending), 1)

    def test_selected_exclusions(self):
        alternative = self.publish(self.draft, self.daily)
        self.save(self.choice, alternative, expected_number=1)
        first = PlanItem.objects.get(version__number=2, position=1)
        self.review(Judgment(first.pk, "excluded", "未装"), draft_number=2, actor=self.peer)
        result = read_exemption(self.asset.pk)
        self.assertTrue(result.can_record)
        item, = result.excluded
        self.assertEqual((item.origin.actor_id, item.note, item.source.steps[1].action),
                         (self.peer.pk, "未装", "查看窗口"))
        self.assertEqual(item.source.template_id, self.key)
        self.assertIsNone(result.current)
        self.assertFalse(ExemptionRecord.objects.exists())

    def test_replacement(self):
        self.review(Judgment(self.m, "excluded", "未装"))
        for number in (2, 3):
            copy_template_draft(self.key, number=number - 1, actor=self.actor, reason="核对")
            self.submit(number)
            self.assertTrue(read_exemption(self.asset.pk).can_record)
            self.resolve(number, passed=number == 3)
            if number == 2:
                self.assertTrue(read_exemption(self.asset.pk).can_record)
        self.assertEqual(read_exemption(self.asset.pk).blockers, ("template_replaced",))
        TemplateDecision._writer.update(reference=" ")
        self.assert_error("plan_inconsistent", read_exemption, self.asset.pk)

    def test_empty_draft_or_damaged_latest_review_never_qualifies(self):
        self.review(Judgment(self.m, "excluded", "未装"))
        self.review(Judgment(self.o, "pending"), expected_number=1)
        ApplicabilityReview._writer.filter(number=2).update(reason=" ")
        self.assert_error("review_inconsistent", read_exemption, self.asset.pk)
        self.save(self.choice, expected_number=1)
        PlanItem._writer.filter(version__number=2).delete()
        self.assert_error("plan_inconsistent", read_exemption, self.asset.pk)
