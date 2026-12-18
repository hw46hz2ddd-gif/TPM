from unittest import skipUnless

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TransactionTestCase

from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.models import ApplicabilityItem, ApplicabilityReview
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.catalog_fixtures import race, while_locked
from apps.maintenance.tests.test_asset_plan_applicability import ApplicabilityFixture


@skipUnless(connection.vendor == "postgresql", "PostgreSQL row locks")
class ApplicabilityRaceTests(ApplicabilityFixture, TransactionTestCase):
    def compete(self, expected):
        def attempt(pk, actor):
            try:
                self.review(Judgment(pk, "applicable", "本次核对"), expected_number=expected, actor=actor)
            except ValidationError as error:
                self.assertEqual(error.code, "review_conflict")
                self.assertEqual(error.params, {"draft_number": 1, "review_number": expected + 1})
                return "conflict"
            return "saved"

        outcomes = race(lambda: attempt(self.m, self.actor), lambda: attempt(self.o, self.peer))
        winner = outcomes.index("saved")
        view = self.read()
        self.assertEqual(view.summary.actor_id, (self.actor.pk, self.peer.pk)[winner])
        self.assertEqual(view.items[winner].origin, view.summary)
        self.assertEqual(view.items[1 - winner].status, "pending")
        self.assertEqual(ApplicabilityItem.objects.count(), (expected + 1) * 2)
        return outcomes

    def test_concurrent_first_reviews(self):
        self.assertCountEqual(self.compete(0), ["saved", "conflict"])
        self.assertEqual(ApplicabilityReview.objects.count(), 1)

    def test_concurrent_different_items_share_one_revision(self):
        self.review(Judgment(self.o, "pending", "待查"))
        self.assertCountEqual(self.compete(1), ["saved", "conflict"])
        self.assertEqual(ApplicabilityReview.objects.count(), 2)
        self.assertEqual(self.read(review_number=1).items[1].note, "待查")

    def review_as_peer(self):
        return self.review(Judgment(self.m, "excluded", "未选配"), actor=self.peer)

    def next_draft(self):
        return self.save(self.choice, expected_number=1)

    def test_new_draft_first_rejects_old_review(self):
        with self.assertRaises(ValidationError) as caught:
            while_locked(self.next_draft, self.review_as_peer)
        self.assertEqual(caught.exception.code, "review_conflict")
        self.assertEqual(caught.exception.params, {"draft_number": 2, "review_number": 0})
        self.assertFalse(ApplicabilityReview.objects.exists())

    def test_review_first_stays_on_previous_draft(self):
        while_locked(self.review_as_peer, self.next_draft)
        view = self.read()
        self.assertEqual((view.number, view.items[0].status), (0, "pending"))
        self.assertEqual(view.previous.matches[0].item.note, "未选配")

    def prepare_replacement(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.submit(2)

    def test_approval_wins_before_review(self):
        self.prepare_replacement()
        with self.assertRaises(ValidationError) as caught:
            while_locked(lambda: self.resolve(2), self.review_as_peer)
        self.assertEqual(caught.exception.code, "review_stale_template")
        self.assertFalse(ApplicabilityReview.objects.exists())

    def test_review_wins_before_approval(self):
        self.prepare_replacement()
        while_locked(self.review_as_peer, lambda: self.resolve(2))
        view = self.read()
        self.assertEqual(view.draft.replacements[0].current_number, 2)
        self.assertEqual(view.items[0].source.number, 1)
        self.assertEqual(view.items[0].origin.actor_id, self.peer.pk)
