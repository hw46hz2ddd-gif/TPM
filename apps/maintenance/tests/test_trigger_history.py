from dataclasses import replace

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.maintenance import asset_plan_triggers as service
from apps.maintenance.asset_plan_applicability import Judgment, save_applicability
from apps.maintenance.catalog_versions import register_catalog
from apps.maintenance.tests.test_catalog_comparison import workbook_bytes
from apps.maintenance.models import (
    ApplicabilityItem, ApplicabilityReview, AssetPlanVersion, TriggerBatch, TriggerCounter, TriggerEntry,
)
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.test_asset_plan_triggers import TriggerFixture


class HistoryFixture(TriggerFixture):
    def setUp(self):
        super().setUp()
        self.expanded()
        self.applicable(self.m, self.month, self.other)
        self.first = self.event(self.m, "weekly")

    def event(self, pk, frequency, action="save", actor=None):
        prior = TriggerEntry.objects.filter(plan_item_id=pk).order_by("-batch__number").first()
        n = TriggerBatch.objects.count() + 1
        review = ApplicabilityReview.objects.order_by("-number").first()
        batch, = TriggerBatch._writer.bulk_create([TriggerBatch(
            version=self.version, asset_uuid=self.asset.pk, draft_number=2, number=n, review=review,
            review_number=review.number, actor=actor or self.peer, change_reason="按手册核对", item_count=1,
        )])
        judgment = review.items.get(plan_item_id=pk)
        row, = TriggerEntry._writer.bulk_create([TriggerEntry(
            batch=batch, plan_item_id=pk, previous=prior, action=action,
            judgment=judgment, origin=judgment.origin,
            parameters={} if action == "clear" else dict(rule="calendar", frequency=frequency, basis=f"手册{n}"),
        )])
        if n == 1:
            TriggerCounter._writer.bulk_create([TriggerCounter(version=self.version, number=n)])
        else:
            TriggerCounter._writer.update(number=n)
        return row

    def log(self, **kwargs):
        return service.trigger_history(self.asset.pk, **kwargs)


class HistoryTests(HistoryFixture, TestCase):
    def test_restore_at_number(self):
        self.event(self.other, "quarterly", actor=self.actor)
        self.event(self.m, "weekly", actor=self.actor)
        self.assertEqual([b.number for b in self.log().batches], [3, 2, 1])
        change, = self.log().batches[0].changes
        self.assertEqual(dict(change.before)["basis"], "手册1")
        self.assertEqual(dict(change.values)["basis"], "手册3")
        old = self.view(number=2)
        self.assertEqual((old.number, old.items[0].last.actor_id), (2, self.peer.pk))
        self.assertEqual(old.items[2].last.actor_id, self.actor.pk)
        self.assertEqual(self.view(number=1).items[2].state, "empty")
        for bad in (0, -1, 4, True, 1.0, "1", 2**31):
            self.assert_error("trigger_not_found", self.view, number=bad)

    def test_only_resubmitted_item_needs_confirmation(self):
        self.event(self.month, "monthly")
        self.applicable(self.o, expected=1)
        self.assertEqual(self.view().items[0].state, "partial")
        self.applicable(self.m, expected=2)
        weekly, monthly, _ = self.view().items
        self.assertEqual((weekly.state, monthly.state), ("reconfirm_required", "partial"))
        self.assertIn("first_due", weekly.missing)
        self.assertEqual(weekly.last.origin.number, 1)
        self.assertEqual(self.view(number=2).items[0].state, "partial")

    def test_only_adjacent_draft(self):
        self.asset.asset_code = "新编号"
        self.asset.save()
        self.save(self.both, expected_number=2)
        view = self.view()
        self.assertEqual((view.number, view.items[0].state), (0, "pending"))
        self.assertEqual((view.previous.draft_number, view.previous.number), (2, 1))
        self.assertEqual(dict(view.previous.matches[0].row.values)["basis"], "手册1")
        self.save(self.both, expected_number=3)
        self.assertEqual(self.view().previous.number, 0)
        self.assertIsNone(self.view().previous.matches[0].row.last)

    def test_adjacent_clear_and_replacement(self):
        self.event(self.m, "weekly", "clear")
        copy_template_draft(self.key, number=1, actor=self.actor, reason="替代")
        self.submit(2)
        self.resolve(2)
        self.save(replace(self.both, number=2), expected_number=2)
        match, = self.view().previous.matches
        self.assertEqual(match.changes, ("version",))
        self.assertEqual(match.row.last.action, "clear")
        self.assertNotIn("basis", dict(match.row.values))
        self.assertFalse(match.row.last.before)
        TriggerCounter._writer.update(number=3)
        self.assertEqual(self.view().previous.state, "unavailable")

    def test_different_task_never_matches(self):
        self.save(self.extra, expected_number=2)
        self.assertEqual(len(self.view().previous.matches), 2)
        self.save(self.choice, expected_number=3)
        self.assertFalse(self.view().previous.matches)

    def test_missing_tail(self):
        entry = self.event(self.m, "weekly", "clear")
        TriggerEntry._writer.filter(pk=entry.pk).delete()
        TriggerBatch._writer.filter(pk=entry.batch_id).delete()
        self.assertEqual(self.log().missing_ranges, ((2, 2),))
        self.assertIn("history_inconsistent", self.view().blockers)
        self.assertFalse(self.view().items[0].values)
        TriggerCounter._writer.all().delete()
        self.assertTrue(self.log().problem)

    def test_moved_batch_and_entry(self):
        target = AssetPlanVersion.objects.get(number=1)
        TriggerBatch._writer.update(version=target)
        for n in (1, 2):
            log = self.log(draft_number=n)
            self.assertTrue(log.problem)
            self.assertIsNone(log.batches[0].actor_id)
            self.assertFalse(log.batches[0].changes)
        TriggerBatch._writer.update(version=self.version)
        TriggerEntry._writer.update(plan_item=self.row)
        for n in (1, 2):
            self.assertTrue(self.log(draft_number=n).problem)

    def test_broken_predecessor(self):
        entry = self.event(self.m, "weekly")
        TriggerEntry._writer.filter(pk=entry.pk).update(previous=None)
        self.assertTrue(self.log().problem)
        self.assertFalse(self.view().items[0].values)

    def damage(self):
        ApplicabilityItem._writer.filter(plan_item_id=self.m, review__number=1).update(note="")

    def test_damaged_origin(self):
        self.event(self.month, "monthly")
        self.applicable(self.m, expected=1)
        self.damage()
        weekly, monthly, _ = self.view().items
        self.assertEqual((weekly.state, monthly.state), ("unverified", "partial"))
        self.assertFalse(weekly.values)
        self.assertTrue(self.log().batches[-1].changes[0].problem)
        self.assertFalse(self.log().problem)

    def test_independent_reconfirmation(self):
        self.applicable(self.m, expected=1)
        self.event(self.m, "weekly", "reconfirm")
        self.damage()
        self.assertEqual(self.view().items[0].state, "partial")
        self.assertFalse(self.log().batches[0].changes[0].before)

    def test_independent_clear(self):
        self.applicable(self.m, expected=1)
        self.event(self.m, "weekly", "clear")
        self.damage()
        self.assertEqual(self.view().items[0].state, "empty")

    def test_role_change_and_new_id(self):
        data = workbook_bytes([("001", "读数", "Maintenance"), ("NEW", "紧固", "Maintenance")])
        catalog = register_catalog(data, filename="new.xlsx", source_ref="revision", actor=self.actor)
        self.approve(catalog)
        draft = self.content(catalog)
        key = catalog.items.get(task_id="NEW").pk
        item = replace(draft.items[0], catalog_item_id=key)
        choice = self.publish(replace(draft, items=(draft.items[1], item)), draft.items[1].catalog_item_id, key)
        self.save(choice, catalog_id=catalog.pk, expected_number=2)
        view = self.view()
        match, = view.previous.matches
        self.assertEqual(match.plan_item_id, view.items[0].item.plan_item_id)
        self.assertIn("responsibility", match.changes)
        self.assertIsNone(match.row.last)
        self.assertEqual(view.items[1].state, "pending")

    def test_exact_history_survives_later_missing_tail(self):
        TriggerCounter._writer.update(number=2)
        self.assertEqual(dict(self.view(number=1).items[0].values)["basis"], "手册1")
        self.assertIn("history_inconsistent", self.view().blockers)

    def test_bounded_queries(self):
        def count(action):
            with CaptureQueriesContext(connection) as queries:
                action()
            self.assertTrue(all(q["sql"].startswith("SELECT") for q in queries))
            return len(queries)

        before = count(self.view), count(self.log)
        for _ in range(3):
            self.event(self.m, "weekly")
            self.event(self.other, "quarterly")
        self.assertEqual((count(self.view), count(self.log)), before)

        def size(code, choice):
            asset = self.make_asset(code)
            self.save(choice, asset_id=asset.pk)
            version = AssetPlanVersion.objects.get(plan__asset=asset)
            changes = tuple(Judgment(pk, "applicable", "手册") for pk in version.items.values_list("pk", flat=True))
            save_applicability(asset.pk, draft_number=1, expected_number=0, actor=self.actor,
                               reason="复核", changes=changes)
            return count(lambda: service.read_triggers(asset.pk))

        many = self.draft.items[0]
        items = tuple(replace(many, steps=many.steps * 3, catalog_item_id=self.catalog_a.items.get(task_id=key).pk)
                      for key in ("Straße", "M-1", "M02"))
        large = self.publish(replace(self.draft, items=items), *(i.catalog_item_id for i in items))
        self.assertEqual(size("small", self.choice), size("large", large))

    def test_same_draft_moved_entry(self):
        TriggerEntry._writer.filter(pk=self.first.pk).update(plan_item_id=self.other)
        self.assertTrue(self.log().problem)
        self.assertFalse(self.log().batches[0].changes)
        self.assertIsNone(self.log().batches[0].actor_id)
        self.assertFalse(self.view().items[2].values)

    def test_before_never_skips_a_damaged_clear(self):
        cleared = self.event(self.m, "weekly", "clear")
        self.event(self.m, "weekly")
        TriggerBatch._writer.filter(pk=cleared.batch_id).update(item_count=2)
        log = self.log()
        self.assertTrue(log.problem)
        self.assertFalse(log.batches[0].changes[0].before)

    def test_unrelated_damaged_review_row_does_not_hide_history(self):
        self.applicable(self.month, expected=1)
        ApplicabilityItem._writer.filter(review__number=1, plan_item_id=self.month).update(note="")
        self.assertEqual(self.view().items[0].state, "partial")
        historical = self.view(number=1)
        self.assertEqual(dict(historical.items[0].values)["basis"], "手册1")
        self.assertEqual(historical.items[1].state, "unverified")
        self.assertFalse(historical.items[1].item.note)
        self.assertIsNone(historical.items[1].item.origin)
