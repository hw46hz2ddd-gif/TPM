from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

from django.db import DatabaseError, transaction
from django.test import TestCase

from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_triggers import TriggerChange as C
from apps.maintenance.models import (
    AssetPlanVersion, InspectionEntry, PlanReviewCounter, PlanReviewDecision, PlanReviewRound,
)
from apps.maintenance.simulation_preparation import prepare_once
from apps.maintenance.simulation_writes import decide_plan_review, submit_plan_review
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.simulation_fixtures import SHIFT, SimulationFixture
from apps.maintenance.tests.test_simulation_edits import EDITORS, EditorCases
from apps.workorders.models import WorkOrder


class DecisionTests(SimulationFixture, TestCase):
    def send(self):
        return submit_plan_review(self.asset.pk, actor=self.actor, expected=prepare_once(self.asset.pk).expected)

    def setUp(self):
        super().setUp()
        self.ready()
        self.first = self.send()

    def decide_round(self, **kwargs):
        opts = dict(key=self.first.key, actor=self.peer, action="returned", note=" 请订正 O01 的班次依据 ")
        return decide_plan_review(self.asset.pk, **(opts | kwargs))

    def test_return_reason(self):
        for bad in ("  ", "x\x00", None, 1):
            self.assertEqual(self.error_code(self.decide_round, note=bad), "invalid_simulation_decision")
        for action in ("approve", "pending", True, None):
            self.assertEqual(self.error_code(self.decide_round, action=action), "invalid_simulation_decision")
        self.assertEqual(self.error_code(self.decide_round, actor=type(self.peer)()), "invalid_actor")
        self.decide_round(actor=self.actor)
        saved = PlanReviewDecision.objects.get()
        self.assertEqual((saved.actor_id, saved.note), (self.actor.pk, "请订正 O01 的班次依据"))
        self.assertEqual(self.error_code(self.decide_round), "simulation_conflict")

    def test_decision_actor_must_have_an_integer_key(self):
        for pk in (True, str(self.actor.pk), float(self.actor.pk), 2**63, 0, -1):
            with self.subTest(pk=pk), transaction.atomic():
                self.peer.pk = pk
                self.assertEqual(self.error_code(self.decide_round), "invalid_actor")
                self.assertFalse(PlanReviewDecision.objects.exists())
                transaction.set_rollback(True)

    def test_wrong_key(self):
        other = self.make_asset("B")
        self.save(self.choice, asset_id=other.pk)
        self.version = AssetPlanVersion.objects.get(plan__asset=other)
        original = self.asset
        self.asset = other
        self.m = self.version.items.get().pk
        self.applicable(self.m)
        self.maintain()
        second = self.send()
        self.asset = original
        for key in (second.key, replace(second.key, asset_id=original.pk),
                    replace(self.first.key, number=True), replace(self.first.key, round_id=True)):
            self.assertEqual(self.error_code(self.decide_round, key=key), "simulation_conflict")
        self.assertFalse(PlanReviewDecision.objects.exists())

    def test_changed_basis(self):
        self.decide_round()
        self.assertIsNone(prepare_once(self.asset.pk).expected)
        self.inspect_save(C(self.other_o, "save", dict(SHIFT, shift_basis="交接后")), number=1, expected_round=1)
        second = self.send()
        self.assertEqual(self.error_code(self.decide_round), "simulation_conflict")
        self.decide_round(key=second.key, action="checked")
        self.assertIsNone(prepare_once(self.asset.pk).expected)
        self.replace_template()
        self.save(replace(self.choice, number=2), expected_number=2, expected_round=2)
        self.version = AssetPlanVersion.objects.get(number=3)
        self.m = self.version.items.get().pk
        self.assertEqual(prepare_once(self.asset.pk).report.pending_ids, (self.m,))
        self.review(Judgment(self.m, "applicable", "复查"), draft_number=3, expected_round=2)
        self.maintain(expected_round=2)
        self.send()
        rows = PlanReviewRound.objects.order_by("number")
        self.assertEqual(list(rows.values_list("draft_number", "number")), [(2, 1), (2, 2), (3, 3)])
        self.assertEqual(rows[0].payload["rows"][0], rows[1].payload["rows"][0])
        self.assertEqual(rows[0].payload["rows"][2]["config"]["values"]["shift_basis"], "交接前")

    def test_checked(self):
        self.asset.asset_code, self.asset.name = "A2", "新名"
        self.asset.save()
        copy_template_draft(self.key, number=1, actor=self.actor, reason="起草")
        with patch("apps.maintenance.simulation_chain.MAX_ROUND", 1):
            r = self.decide_round(action="checked", note="")
        p = prepare_once(self.asset.pk)
        self.assertEqual((r.state, r.external_count, p.locked, WorkOrder.objects.count()), ("checked", 4, False, 0))
        self.assertEqual(len(p.external), 4)

    def test_only_return(self):
        self.replace_template()
        self.assertEqual(self.error_code(self.decide_round, action="checked"), "simulation_return_only")
        self.assertTrue(prepare_once(self.asset.pk).locked)
        self.assertEqual(self.decide_round().state, "returned")
        self.assertEqual(prepare_once(self.asset.pk).report.state, "须重选")

    def test_damage(self):
        for model, change, count in [(InspectionEntry, dict(parameters={}), 4),
                                     (PlanReviewRound, dict(payload={}), None)]:
            with self.subTest(model=model), transaction.atomic():
                model._writer.update(**change)
                self.assertEqual(self.error_code(self.decide_round, action="checked"), "simulation_return_only")
                self.assertEqual(self.decide_round().external_count, count)
                transaction.set_rollback(True)
        PlanReviewCounter._writer.update(number=2)
        for action in ("checked", "returned"):
            self.assertEqual(self.error_code(self.decide_round, action=action), "simulation_inconsistent")

    def test_decision_before_submission_rolls_back(self):
        earlier = PlanReviewRound.objects.get().submitted_at - timedelta(seconds=1)
        with patch("django.utils.timezone.now", return_value=earlier):
            for action in ("returned", "checked"):
                self.assertEqual(self.error_code(self.decide_round, action=action), "simulation_clock_conflict")
        self.assertTrue(prepare_once(self.asset.pk).locked)
        self.assertFalse(PlanReviewDecision.objects.exists())
        self.assertEqual(self.decide_round().state, "returned")

    def test_resubmission_before_previous_decision_rolls_back(self):
        self.decide_round()
        self.inspect_save(C(self.other_o, "save", dict(SHIFT, shift_basis="交接后")), number=1, expected_round=1)
        earlier = PlanReviewRound.objects.get().submitted_at
        with patch("django.utils.timezone.now", return_value=earlier):
            self.assertEqual(self.error_code(self.send), "simulation_clock_conflict")
        self.assertEqual((PlanReviewRound.objects.count(), PlanReviewCounter.objects.get().number), (1, 1))
        self.assertEqual(self.send().key.number, 2)

    def test_rollback(self):
        with patch("apps.maintenance.simulation_writes._finish", side_effect=DatabaseError), self.assertRaises(DatabaseError):
            self.decide_round()
        self.assertEqual((PlanReviewRound.objects.get().state, PlanReviewDecision.objects.count()), ("pending", 0))


class LateEdits(EditorCases, TestCase):
    def test_old_edit_after_round_trip(self):
        for name in EDITORS:
            with self.subTest(name=name), transaction.atomic():
                edit = self.editor(name)
                key = submit_plan_review(self.asset.pk, actor=self.peer, expected=prepare_once(self.asset.pk).expected).key
                self.assertEqual(self.error_code(edit), "simulation_locked")
                decide_plan_review(self.asset.pk, key=key, actor=self.peer, action="returned", note="修改")
                self.assertEqual(self.error_code(edit), "simulation_conflict")
                edit(expected_round=1)
                transaction.set_rollback(True)
