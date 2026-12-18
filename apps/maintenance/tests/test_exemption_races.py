from unittest import skipUnless

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TransactionTestCase

from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.models import ExemptionRecord
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.catalog_fixtures import race, while_locked
from apps.maintenance.tests.test_exemption_writes import ExemptionFixture


@skipUnless(connection.vendor == "postgresql", "PostgreSQL row locks")
class RaceTests(ExemptionFixture, TransactionTestCase):
    def compete(self, number, actions):
        def attempt(action, actor):
            try:
                self.write(action, number, actor=actor)
            except ValidationError as exc:
                self.assertEqual(exc.code, "exemption_conflict")
                self.assertEqual(exc.params, {"draft_number": 1, "review_number": 1, "number": number + 1})
                return False
            return True

        outcomes = race(lambda: attempt(actions[0], self.actor), lambda: attempt(actions[1], self.peer))
        self.assertCountEqual(outcomes, [True, False])
        winner = outcomes.index(True)
        result = self.view()
        self.assertEqual(result.latest.actor_id, (self.actor.pk, self.peer.pk)[winner])
        self.assertEqual(result.latest.action, actions[winner])
        self.assertEqual((result.number, ExemptionRecord.objects.count()), (number + 1, number + 1))

    def test_first_save(self):
        self.compete(0, ("record", "record"))

    def test_correct_withdraw(self):
        self.write()
        self.compete(1, ("correct", "withdraw"))

    def update_operator(self):
        self.review(Judgment(self.o, "pending", "补录"), expected_number=1)

    def maintenance(self):
        self.review(self.exclude, expected_number=1)

    def next_draft(self):
        self.save(self.both, expected_number=1)

    def loses(self, first, code="exemption_conflict", *, draft=1, review=2):
        with self.assertRaises(ValidationError) as caught:
            while_locked(first, self.write)
        self.assertEqual(caught.exception.code, code)
        if code == "exemption_conflict":
            self.assertEqual(caught.exception.params, {"draft_number": draft, "review_number": review, "number": 0})
        self.assertFalse(ExemptionRecord.objects.exists())

    def test_operator_race(self):
        self.loses(self.update_operator)

    def test_operator_after_record(self):
        while_locked(self.write, self.update_operator)
        result = self.view()
        self.assertEqual((result.state, result.review_number, result.current.review_number), ("recorded", 2, 1))

    def test_maintenance_race(self):
        self.loses(self.maintenance)

    def test_maintenance_after_record(self):
        while_locked(self.write, self.maintenance)
        result = self.view()
        self.assertEqual((result.state, result.latest.review_number), ("reconfirm_required", 1))

    def test_draft_race(self):
        self.loses(self.next_draft, draft=2, review=0)

    def test_draft_after_record(self):
        while_locked(self.write, self.next_draft)
        result = self.view()
        self.assertEqual((result.number, result.state), (0, "unrecorded"))
        self.assertEqual(result.previous.latest.reason, "仅需点检")

    def prepare_replacement(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.submit(2)

    def test_approval_race(self):
        self.prepare_replacement()
        self.loses(lambda: self.resolve(2), "exemption_stale_template")

    def test_approval_after_record(self):
        self.prepare_replacement()
        while_locked(self.write, lambda: self.resolve(2))
        result = self.view()
        self.assertEqual((result.state, result.latest.review_number), ("template_replaced", 1))
        self.assertIsNone(result.current)

    def test_account_deleted_before_lock(self):
        self.loses(lambda: type(self.peer).objects.filter(pk=self.peer.pk).delete(), "invalid_actor")
