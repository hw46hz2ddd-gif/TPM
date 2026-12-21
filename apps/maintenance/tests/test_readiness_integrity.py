from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.test import TestCase

from apps.maintenance import asset_plan_readiness as service
from apps.maintenance.asset_plan_applicability import Judgment, save_applicability
from apps.maintenance.models import (
    ApplicabilityItem, ApplicabilityReview, AssetPlanVersion, ExemptionCounter, TemplateDecision, TriggerCounter,
)
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.test_exemption_writes import ExemptionFixture
from apps.maintenance.tests.test_trigger_history import HistoryFixture
from apps.maintenance.tests.test_trigger_writes import WriteFixture


class IntegrityTests(WriteFixture, TestCase):
    def report(self):
        return service.read_plan_readiness(self.asset.pk)

    def submit_next(self, number):
        copy_template_draft(self.key, number=number - 1, actor=self.actor, reason="换版")
        self.submit(number)

    def test_only_approved_replaces(self):
        self.submit_next(2)
        pending = self.report()
        self.resolve(2, passed=False)
        rejected = self.report()
        self.submit_next(3)
        self.resolve(3)
        replaced = self.report()
        self.assertEqual((pending.state, rejected.state, replaced.state), ("仍需补录", "仍需补录", "须重选"))
        self.assertEqual((replaced.incomplete_ids, replaced.exemption.action), ((), None))
        self.assertEqual(replaced.rows, pending.rows)

    def test_replaced_numbers(self):
        self.submit_next(2)
        self.resolve(2, passed=False)
        self.submit_next(3)
        self.resolve(3)
        r = self.report()
        self.assertEqual((r.templates[0].number, r.templates[0].current_number), (1, 3))
        self.assertEqual(r.maintenance, "须重选")

    def test_wrong_owner(self):
        other = self.make_asset("B")
        self.save(self.both, asset_id=other.pk)
        target = AssetPlanVersion.objects.get(plan__asset=other)
        ApplicabilityReview._writer.update(version=target)
        r = self.report()
        self.assertEqual((r.state, r.rows, r.review_number), ("无法核实", (), None))
        self.assertEqual((r.maintenance, r.operator), ("无法核实", "无法核实"))
        self.assertEqual(r.problems[0].code, "review_inconsistent")

    def test_equal_local_review(self):
        self.save(self.choice, expected_number=1)
        local = AssetPlanVersion.objects.get(plan__asset=self.asset, number=2).items.get()
        self.review(Judgment(local.pk, "applicable", "本机"), draft_number=2)
        verified_local = self.report()
        other = self.make_asset("B")
        self.save(self.choice, asset_id=other.pk)
        foreign = AssetPlanVersion.objects.get(plan__asset=other).items.get()
        save_applicability(other.pk, draft_number=1, expected_number=0, actor=self.peer, reason="外来",
                           changes=(Judgment(foreign.pk, "excluded", "外设备特有说明"),))
        ApplicabilityItem._writer.filter(plan_item=foreign).update(plan_item=local)
        self.assertEqual(self.report(), verified_local)

    def test_redaction(self):
        other = self.make_asset("B")
        self.save(self.both, asset_id=other.pk)
        target = AssetPlanVersion.objects.get(plan__asset=other)
        ApplicabilityReview._writer.update(version=target, reason="外设备特有说明")
        r = service.read_plan_readiness(other.pk)
        self.assertNotIn("外设备特有说明", repr(r))
        self.assertIsNone(r.operator_counts)
        self.assertFalse(r.rows)

    def test_damaged_tail(self):
        self.write()
        TriggerCounter._writer.update(number=2)
        r = self.report()
        self.assertEqual((r.state, r.operator), ("无法核实", "待判断"))
        self.assertEqual((r.config_number, r.rows[0].values), (None, ()))
        self.assertEqual(r.problems[0].code, "history_inconsistent")

    def test_damage_beats_replacement(self):
        self.write()
        self.submit_next(2)
        self.resolve(2)
        TriggerCounter._writer.update(number=2)
        r = self.report()
        self.assertEqual((r.state, r.templates[0].current_number), ("无法核实", 2))
        self.assertEqual(r.incomplete_ids, ())

    def test_bad_approval(self):
        TemplateDecision._writer.update(reference="")
        r = self.report()
        self.assertEqual((r.problems[0].code, r.templates, r.rows), ("plan_inconsistent", (), ()))
        self.assertIsNone(r.config_number)

    def test_unused_prior_damage(self):
        self.write()
        self.save(self.both, expected_number=1)
        before = self.report()
        TriggerCounter._writer.update(number=2)
        self.assertEqual(self.report(), before)

    def test_database_error(self):
        with patch.object(service, "capture", side_effect=DatabaseError):
            self.assertRaises(DatabaseError, service.read_plan_readiness, self.asset.pk)
        with patch.object(service, "capture", side_effect=ValidationError("unexpected", code="unexpected")):
            self.assert_error("unexpected", self.report)


class ExemptionIntegrityTests(ExemptionFixture, TestCase):
    def test_damaged_exemption_is_not_obsolete(self):
        self.write()
        self.review(Judgment(self.m, "applicable", "恢复"), expected_number=1)
        ExemptionCounter._writer.update(number=2)
        r = service.read_plan_readiness(self.asset.pk)
        self.assertEqual((r.state, r.exemption_number, r.exemption.action), ("无法核实", None, None))
        self.assertIsNone(r.exemption.eligible)
        self.assertNotIn("X-17", repr(r))
        self.assertEqual(r.problems[0].area, "exemption")


class EvidenceTests(HistoryFixture, TestCase):
    def test_bad_row_keeps_other_verified_parameters(self):
        self.event(self.month, "monthly")
        self.applicable(self.m, expected=1)
        ApplicabilityItem._writer.filter(plan_item_id=self.m, review__number=1).update(note="")
        r = service.read_plan_readiness(self.asset.pk)
        self.assertEqual((r.state, r.rows[0].state), ("无法核实", "unverified"))
        self.assertEqual((r.problems[0].position, r.rows[0].values), (1, ()))
        self.assertEqual(r.rows[2].state, "partial")
        self.assertEqual(r.config_number, 2)
