from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

from django.db import DatabaseError, transaction
from django.test import TestCase

from apps.maintenance.models import PlanReviewCounter, PlanReviewRound
from apps.maintenance.simulation_chain import read_chain
from apps.maintenance.simulation_preparation import prepare_once
from apps.maintenance.simulation_writes import submit_plan_review
from apps.maintenance.tests.simulation_fixtures import SimulationFixture
from apps.maintenance.tests.test_simulation_edits import EDITORS, EditorCases


class SubmitTests(SimulationFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.ready()
        self.point = prepare_once(self.asset.pk).expected

    def send(self, **kwargs):
        return submit_plan_review(self.asset.pk, **(dict(actor=self.actor, expected=self.point) | kwargs))

    def test_submit(self):
        r = self.send()
        self.assertEqual((r.key.number, r.state, r.external_count), (1, "pending", 4))
        chain = read_chain(self.asset.pk)
        self.assertEqual((chain.head, chain.pending.submitted_by_id), (1, self.actor.pk))
        self.assertEqual(self.save(self.choice, asset_id=self.make_asset("B").pk).summary.number, 1)

    def test_submission_before_draft_rolls_back(self):
        with patch("django.utils.timezone.now", return_value=self.version.created_at - timedelta(seconds=1)):
            self.assertEqual(self.error_code(self.send), "simulation_clock_conflict")
        self.assertEqual((PlanReviewRound.objects.count(), PlanReviewCounter.objects.count()), (0, 0))
        self.assertEqual(self.send().key.number, 1)

    def test_replay(self):
        self.send()
        self.assertEqual(self.error_code(self.send), "simulation_locked")
        self.assertEqual(PlanReviewRound.objects.count(), 1)

    def test_stale(self):
        point = self.point
        coords = point.coordinates
        for p in (replace(point, coordinates=replace(coords, approval_id=coords.approval_id + 1)),
                  replace(point, evidence_digest="0" * 64), replace(point, state="returned")):
            self.assertEqual(self.error_code(self.send, expected=p), "simulation_conflict")
        self.asset.asset_code = "A2"
        self.asset.save()
        self.assertEqual(self.error_code(self.send), "simulation_conflict")
        self.point = prepare_once(self.asset.pk).expected
        self.replace_template()
        self.assertEqual(self.error_code(self.send), "simulation_conflict")
        self.assertFalse(PlanReviewRound.objects.exists())

    def test_strict_version(self):
        p = self.point
        for wrong in (None, True, replace(p, plan_id=True),
                      replace(p, coordinates=replace(p.coordinates, inspection_number=True)),
                      replace(p, coordinates=replace(p.coordinates, config_tail=(1, False))),
                      replace(p, templates=(replace(p.templates[0], number=True), *p.templates[1:]))):
            self.assertEqual(self.error_code(self.send, expected=wrong), "invalid_simulation_version")
        self.assertEqual(self.error_code(submit_plan_review, self.make_asset("B").pk,
                                         expected=p, actor=self.peer), "simulation_conflict")

    def test_actor(self):
        users = type(self.actor)
        deleted = users.objects.create_user(username="gone")
        users.objects.filter(pk=deleted.pk).delete()
        users.objects.filter(pk=self.actor.pk).update(is_active=False)
        for actor in (users(), deleted, self.actor, None):
            self.assertEqual(self.error_code(self.send, actor=actor), "invalid_actor")

    def test_submission_actor_cannot_alias_another_account(self):
        self.peer.pk = str(self.actor.pk)
        self.assertEqual(self.error_code(self.send, actor=self.peer), "invalid_actor")
        self.assertFalse(PlanReviewRound.objects.exists())

    def test_submit_rollback(self):
        with patch.object(PlanReviewCounter._writer, "bulk_create", side_effect=DatabaseError), self.assertRaises(DatabaseError):
            self.send()
        self.assertEqual((PlanReviewRound.objects.count(), PlanReviewCounter.objects.count()), (0, 0))

    def test_no_more_numbers(self):
        with patch("apps.maintenance.simulation_chain.MAX_ROUND", 0):
            self.assertEqual(self.error_code(self.send), "simulation_exhausted")


class StaleEditorTests(EditorCases, TestCase):
    def test_no_prior_version_can_replace_latest(self):
        for name in EDITORS:
            with self.subTest(name=name), transaction.atomic():
                write = self.editor(name)
                token = prepare_once(self.asset.pk).expected
                write()
                self.assertEqual(self.error_code(submit_plan_review, self.asset.pk, expected=token, actor=self.actor),
                                 "simulation_conflict")
                self.assertFalse(PlanReviewRound.objects.exists())
                transaction.set_rollback(True)
