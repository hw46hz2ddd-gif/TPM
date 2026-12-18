from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from queue import Queue
from time import monotonic, sleep
from unittest import skipUnless

from django.db import connection, connections, transaction
from django.test import TransactionTestCase

from apps.maintenance.asset_plan_drafts import InvalidSelection, PlanConflict
from apps.maintenance.asset_plan_history import read_asset_plan_draft
from apps.maintenance.models import AssetPlanVersion
from apps.maintenance.template_reviews import copy_template_draft, effective_template
from apps.maintenance.tests.catalog_fixtures import race
from apps.maintenance.tests.test_asset_plan_drafts import PlanFixture


@skipUnless(connection.vendor == "postgresql", "PostgreSQL row locks")
class DraftRaceTests(PlanFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.peer = type(self.actor).objects.create_user(username="peer-editor")
        self.daily_choice = replace(self.choice, item_ids=(self.daily,))

    def compete(self, expected):
        def attempt(choice, actor):
            try:
                self.save(choice, expected_number=expected, actor=actor)
            except PlanConflict as conflict:
                return conflict.current_number
            return "saved"

        outcomes = race(lambda: attempt(self.choice, self.actor), lambda: attempt(self.daily_choice, self.peer))
        self.assertCountEqual(outcomes, ["saved", expected + 1])
        self.assertEqual(AssetPlanVersion.objects.count(), expected + 1)
        winner = outcomes.index("saved")
        draft = read_asset_plan_draft(self.asset.pk)
        self.assertEqual(draft.summary.created_by_id, (self.actor.pk, self.peer.pk)[winner])
        self.assertEqual(draft.templates, ((self.choice,), (self.daily_choice,))[winner])

    def test_concurrent_first_saves(self):
        self.compete(0)
        self.assertEqual(self.counts(), (1, 1, 1, 1))

    def test_concurrent_revisions(self):
        self.save(self.choice)
        self.compete(1)
        self.assertEqual(read_asset_plan_draft(self.asset.pk, number=1).templates, (self.choice,))

    def test_opposite_template_orders_on_separate_assets(self):
        other = self.make_asset("B")
        second = self.publish(self.draft, self.daily)
        race(lambda: self.save(self.choice, second),
             lambda: self.save(second, self.choice, asset_id=other.pk, actor=self.peer))
        self.assertEqual(read_asset_plan_draft(self.asset.pk).templates, (self.choice, second))
        self.assertEqual(read_asset_plan_draft(other.pk).templates, (second, self.choice))
        self.assertEqual(self.counts(), (2, 2, 4, 4))

    def while_locked(self, first, second):
        """Keep the winner uncommitted until PostgreSQL sees the other transaction waiting."""
        ready = Queue()

        def worker():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '6s'")
                    cursor.execute("SET statement_timeout = '10s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    ready.put(cursor.fetchone()[0])
                return second()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                first()
                future = pool.submit(worker)
                pid = ready.get(timeout=5)
                deadline = monotonic() + 4
                with connection.cursor() as cursor:
                    while True:
                        cursor.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", [pid])
                        if cursor.fetchone()[0]:
                            break
                        if future.done():
                            future.result()
                            self.fail("The competing operation completed before the template lock was released")
                        self.assertLess(monotonic(), deadline, "No template lock wait observed")
                        sleep(0.01)
            return future.result(timeout=10)

    def pending(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.submit(2)

    def test_approval_wins_before_save(self):
        self.pending()

        def save_old():
            try:
                self.save(self.choice, actor=self.peer)
            except InvalidSelection as error:
                return [issue.code for issue in error.preview.issues]

        self.assertEqual(self.while_locked(lambda: self.resolve(2), save_old), ["template_changed"])
        self.assertEqual(self.counts(), (0, 0, 0, 0))

    def test_save_wins_before_approval(self):
        self.pending()
        self.while_locked(lambda: self.save(self.choice), lambda: self.resolve(2, actor=self.peer))
        draft = read_asset_plan_draft(self.asset.pk)
        self.assertEqual(draft.items[0].number, 1)
        self.assertEqual(draft.replacements[0].current_number, 2)

    def test_removed_template_is_locked_until_revision_commit(self):
        self.save(self.choice)
        self.pending()
        other = self.publish(self.draft, self.daily)
        self.while_locked(lambda: self.save(other, expected_number=1), lambda: self.resolve(2, actor=self.peer))
        self.assertEqual(effective_template(self.key).number, 2)
        self.assertEqual(read_asset_plan_draft(self.asset.pk).templates, (other,))
