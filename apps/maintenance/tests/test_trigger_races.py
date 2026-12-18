from concurrent.futures import ThreadPoolExecutor
from unittest import skipUnless

from django.core.exceptions import ValidationError
from django.db import connection, connections
from django.test import TransactionTestCase

from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.models import TriggerBatch, TriggerEntry
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.catalog_fixtures import race, while_locked
from apps.maintenance.tests.test_trigger_writes import WriteFixture


@skipUnless(connection.vendor == "postgresql", "PostgreSQL row locks")
class TriggerRaceTests(WriteFixture, TransactionTestCase):
    def test_disjoint_items_share_counter(self):
        self.expanded()
        self.applicable(self.m, self.month)

        def attempt(pk, actor):
            try:
                self.write(TriggerChange(pk, "save", {"basis": "手册"}), actor=actor)
            except ValidationError as exc:
                self.assertEqual(exc.code, "trigger_conflict")
                self.assertEqual(exc.params, {"draft_number": 2, "review_number": 1, "number": 1})
                return None
            return pk

        outcomes = race(lambda: attempt(self.m, self.actor), lambda: attempt(self.month, self.peer))
        self.assertEqual(outcomes.count(None), 1)
        self.assertEqual(TriggerEntry.objects.get().plan_item_id, next(filter(None, outcomes)))
        self.assertEqual(self.view().number, 1)

    def loses(self, first, code="trigger_conflict", draft=1, review=2):
        with self.assertRaises(ValidationError) as caught:
            while_locked(first, self.write)
        self.assertEqual(caught.exception.code, code)
        if code == "trigger_conflict":
            self.assertEqual(caught.exception.params, {"draft_number": draft, "review_number": review, "number": 0})
        self.assertFalse(TriggerBatch.objects.exists())

    def test_review_race(self):
        self.loses(lambda: self.applicable(self.o, expected=1))

    def test_review_after_save(self):
        while_locked(self.write, lambda: self.applicable(self.o, expected=1))
        self.assertEqual(self.view().items[0].state, "partial")
        correction = TriggerChange(self.m, "save", {"basis": "修改"})
        while_locked(lambda: self.write(correction, number=1, expected=2),
                     lambda: self.applicable(self.m, expected=2))
        self.assertEqual(self.view().items[0].state, "reconfirm_required")

    def test_new_draft_race(self):
        self.loses(lambda: self.save(self.both, expected_number=1), draft=2, review=0)

    def test_new_draft_after_save(self):
        while_locked(self.write, lambda: self.save(self.both, expected_number=1))
        view = self.view()
        self.assertEqual((view.number, view.previous.number), (0, 1))
        self.assertEqual(self.view(draft_number=1, number=1).items[0].state, "partial")

    def replacement(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.submit(2)

    def test_template_approval_race(self):
        self.replacement()
        self.loses(lambda: self.resolve(2), "trigger_stale_template")

    def test_template_approval_after_save(self):
        self.replacement()
        while_locked(self.write, lambda: self.resolve(2))
        self.assertIn("template_replaced", self.view().blockers)
        self.assertEqual(self.view(number=1).number, 1)

    def disable(self):
        type(self.peer).objects.filter(pk=self.peer.pk).update(is_active=False)

    def test_disable_actor_race(self):
        self.loses(self.disable, "invalid_actor")

    def test_disable_after_save(self):
        while_locked(self.write, self.disable)
        self.assertEqual(self.view(number=1).items[0].last.actor_id, self.peer.pk)

    def test_read_during_commit(self):
        self.write()
        submitted = False

        def correct():
            try:
                self.write(TriggerChange(self.m, "save", {"basis": "补充"}), number=1)
            finally:
                connections.close_all()

        def interleave(execute, sql, params, many, context):
            nonlocal submitted
            result = execute(sql, params, many, context)
            if not submitted and "maintenance_triggercounter" in sql:
                submitted = True
                with ThreadPoolExecutor(max_workers=1) as executor:
                    executor.submit(correct).result(timeout=10)
            return result

        with connection.execute_wrapper(interleave):
            view = self.view()
        self.assertTrue(submitted)
        self.assertFalse(view.blockers)
        self.assertEqual((view.number, dict(view.items[0].values)["basis"]), (1, "手册"))
        self.assertEqual(self.view().number, 2)
