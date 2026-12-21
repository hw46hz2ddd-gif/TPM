from unittest import skipUnless

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TransactionTestCase

from apps.maintenance.models import PlanReviewDecision, PlanReviewRound
from apps.maintenance.simulation_preparation import prepare_once
from apps.maintenance.simulation_writes import decide_plan_review, submit_plan_review
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.catalog_fixtures import race, while_locked
from apps.maintenance.tests.test_simulation_edits import EDITORS, EditorCases


class RaceFixture(EditorCases):
    def sender(self):
        token = prepare_once(self.asset.pk).expected
        self.assertIsNotNone(token)
        return lambda: submit_plan_review(self.asset.pk, actor=self.peer, expected=token)

    def disable(self):
        type(self.actor).objects.filter(pk=self.peer.pk).update(is_active=False)

    def replacement(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.submit(2)
        return lambda: self.resolve(2)


@skipUnless(connection.vendor == "postgresql", "PostgreSQL row locks")
class SubmitRaces(RaceFixture, TransactionTestCase):
    def test_two_submitters(self):
        self.ready()
        send = self.sender()

        def attempt():
            try:
                return send().state
            except ValidationError as exc:
                return exc.code

        self.assertCountEqual(race(attempt, attempt), ["pending", "simulation_locked"])
        self.assertEqual(PlanReviewRound.objects.count(), 1)

    def test_replace_first(self):
        self.ready()
        self.assertEqual(self.error_code(while_locked, self.replacement(), self.sender()), "simulation_conflict")

    def test_replace_after(self):
        self.ready()
        while_locked(self.sender(), self.replacement())
        self.assertEqual(prepare_once(self.asset.pk).report.state, "须重选")
        self.assertEqual(PlanReviewRound.objects.get().state, "pending")

    def test_disable_first(self):
        self.ready()
        self.assertEqual(self.error_code(while_locked, self.disable, self.sender()), "invalid_actor")
        self.assertFalse(PlanReviewRound.objects.exists())

    def test_disable_after(self):
        self.ready()
        while_locked(self.sender(), self.disable)
        self.assertEqual(PlanReviewRound.objects.get().submitted_by_id, self.peer.pk)


def editor_race(name, submit_first):
    def run(self):
        edit = self.editor(name)
        send = self.sender()
        if submit_first:
            self.assertEqual(self.error_code(while_locked, send, edit), "simulation_locked")
            self.assertEqual(PlanReviewRound.objects.get().state, "pending")
        else:
            self.assertEqual(self.error_code(while_locked, edit, send), "simulation_conflict")
            self.assertFalse(PlanReviewRound.objects.exists())
    return run


for editor in EDITORS:
    setattr(SubmitRaces, "test_editor_waits_" + editor, editor_race(editor, True))
    setattr(SubmitRaces, "test_submit_waits_" + editor, editor_race(editor, False))


@skipUnless(connection.vendor == "postgresql", "PostgreSQL row locks")
class DecisionRaces(RaceFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.ready()
        self.round_key = self.sender()().key

    def decide_round(self, action="checked"):
        return decide_plan_review(self.asset.pk, key=self.round_key, actor=self.peer, action=action, note="复查")

    def test_decision_race(self):
        def attempt(action):
            try:
                return self.decide_round(action).state
            except ValidationError as exc:
                return exc.code

        outcomes = race(lambda: attempt("returned"), lambda: attempt("checked"))
        decision = PlanReviewDecision.objects.get()
        self.assertCountEqual(outcomes, ["simulation_conflict", decision.action])
        self.assertEqual(PlanReviewRound.objects.get().state, decision.action)

    def test_replace_first(self):
        self.assertEqual(self.error_code(while_locked, self.replacement(), self.decide_round), "simulation_return_only")
        self.assertEqual(self.decide_round("returned").state, "returned")

    def test_checked_first(self):
        while_locked(self.decide_round, self.replacement())
        self.assertEqual(PlanReviewRound.objects.get().state, "checked")

    def test_disable_before_checked(self):
        self.assertEqual(self.error_code(while_locked, self.disable, self.decide_round), "invalid_actor")
        self.assertFalse(PlanReviewDecision.objects.exists())

    def test_disable_before_return(self):
        self.assertEqual(self.error_code(while_locked, self.disable, lambda: self.decide_round("returned")), "invalid_actor")
        self.assertFalse(PlanReviewDecision.objects.exists())

    def test_disable_after_checked(self):
        while_locked(self.decide_round, self.disable)
        self.assertEqual(PlanReviewDecision.objects.get().action, "checked")

    def test_disable_after_return(self):
        while_locked(lambda: self.decide_round("returned"), self.disable)
        self.assertEqual(PlanReviewDecision.objects.get().action, "returned")
