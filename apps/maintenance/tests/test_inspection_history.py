from django.test import TestCase

from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_history import _require_asset
from apps.maintenance.asset_plan_inspections import _current
from apps.maintenance.inspection_history import capture, inspection_history
from apps.maintenance.models import (
    ApplicabilityItem, ApplicabilityReview, AssetPlanVersion, InspectionBatch, InspectionCounter, InspectionEntry,
)
from apps.maintenance.tests.inspection_fixtures import InspectionFixture
from apps.maintenance.tests.test_trigger_rules import TIME
from apps.maintenance.trigger_rules import encode


class InspectionHistoryTests(InspectionFixture, TestCase):
    def current(self):
        return _current(_require_asset(self.asset.pk), self.version, capture(self.version))

    def log(self):
        return inspection_history(self.asset.pk, draft_number=self.version.number)

    def seed(self, count=1):
        self.applicable(self.o)
        review = ApplicabilityReview.objects.get()
        judgment = ApplicabilityItem.objects.get(plan_item_id=self.o)
        def insert(obj):
            return type(obj)._writer.bulk_create([obj])[0]

        previous = None
        for n in range(1, count + 1):
            batch = insert(InspectionBatch(
                version=self.version, number=n, draft_number=self.version.number, asset_uuid=self.asset.pk,
                review=review, review_number=1, actor=self.peer, item_count=1, change_reason="复核",
            ))
            data = encode(dict(TIME, rule="calendar", frequency="daily", basis=f"依据{n}"))
            previous = insert(InspectionEntry(
                batch=batch, plan_item_id=self.o, origin=review, judgment=judgment,
                action="save", parameters=data, previous=previous,
            ))
        insert(InspectionCounter(version=self.version, number=count))

    def test_only_operator_rows(self):
        view = self.current()
        self.assertEqual(tuple(x.item.plan_item_id for x in view.items), (self.o,))
        self.assertEqual((view.number, view.blockers), (0, ("operator_pending",)))
        self.review(Judgment(self.o, "excluded", "无此动作"))
        self.assertEqual(self.current().blockers, ("all_excluded",))
        self.save(self.choice, expected_number=1)
        self.version = AssetPlanVersion.objects.get(number=2)
        self.assertEqual(self.current().blockers, ("no_operator",))

    def test_empty_both_cadences(self):
        self.add_other()
        self.applicable(self.o, self.other_o)
        daily, other = self.current().items
        self.assertEqual((daily.state, daily.missing), ("empty", ("first_due", "basis", "calendar")))
        self.assertEqual((other.state, other.missing), ("empty", ("rule",)))

    def test_counter_missing(self):
        self.seed()
        InspectionCounter._writer.all().delete()
        view = self.current()
        self.assertEqual((view.number, view.blockers), (None, ("history_inconsistent",)))
        self.assertIsNone(self.log().number)
        self.assertFalse(view.items[0].values)

    def test_lost_tail(self):
        self.seed()
        InspectionCounter._writer.update(number=2)
        self.assertEqual(self.log().missing_ranges, ((2, 2),))
        self.assertEqual(self.current().items[0].state, "unverified")

    def test_foreign_claim(self):
        self.seed()
        self.save(self.both, expected_number=1)
        foreign = AssetPlanVersion.objects.get(number=2)
        InspectionBatch._writer.update(version=foreign, change_reason="外来理由")
        for version in (self.version, foreign):
            self.version = version
            log = self.log()
            self.assertTrue(log.problem)
            self.assertNotIn("外来理由", repr(log))
            self.assertIsNone(log.batches[0].actor_id)

    def test_cross_role(self):
        self.seed()
        InspectionEntry._writer.update(plan_item_id=self.m, judgment=ApplicabilityItem.objects.get(plan_item_id=self.m))
        self.assertTrue(self.log().problem)
        self.assertFalse(self.log().batches[0].changes)

    def test_broken_predecessor(self):
        self.seed(2)
        InspectionEntry._writer.filter(batch__number=2).update(previous=None)
        self.assertTrue(self.log().problem)
        self.assertFalse(self.current().items[0].values)

    def test_fake_judgment(self):
        self.seed()
        InspectionEntry._writer.update(judgment=ApplicabilityItem.objects.get(plan_item_id=self.m))
        self.assertTrue(self.log().problem)

    def test_stored_runtime_forbidden(self):
        self.seed()
        InspectionEntry._writer.update(parameters={"rule": "dual", "frequency": "daily"})
        row, = self.current().items
        self.assertEqual((row.state, row.values), ("unverified", ()))

    def test_later_full_save(self):
        self.seed(2)
        InspectionEntry._writer.filter(batch__number=1).update(parameters={"rule": "unknown"})
        row, = self.current().items
        history = self.log()
        self.assertEqual((row.state, history.batches[0].changes[0].before), ("filled", ()))
        self.assertEqual(dict(row.values)["basis"], "依据2")
        self.assertTrue(history.batches[1].changes[0].problem)

    def test_same_broken_origin(self):
        self.seed(2)
        self.applicable(self.o, expected=1)
        ApplicabilityItem._writer.filter(plan_item_id=self.o, review__number=1).update(note="")
        row, = self.current().items
        self.assertEqual((row.state, row.values), ("unverified", ()))

    def test_counter_rollback_hides_untrusted_tail(self):
        self.seed(2)
        InspectionBatch._writer.filter(number=2).update(change_reason="越界理由")
        InspectionCounter._writer.update(number=1)
        log = self.log()
        bad, good = log.batches
        self.assertTrue(bad.problem)
        self.assertEqual((bad.number, bad.actor_id, bad.changes, bad.change_reason), (None, None, (), ""))
        self.assertNotIn("越界理由", repr(log))
        self.assertNotIn("依据2", repr(log))
        self.assertEqual((good.number, good.actor_id), (1, self.peer.pk))
        self.assertEqual(dict(good.changes[0].values)["basis"], "依据1")
        InspectionCounter._writer.all().delete()
        self.assertTrue(all(b.problem and b.actor_id is None and not b.changes for b in self.log().batches))

    def test_misnumbered_batch_cannot_invent_missing_ranges(self):
        self.seed(2)
        InspectionBatch._writer.filter(number=2).update(number=9)
        log = self.log()
        self.assertEqual(log.missing_ranges, ((2, 2),))
        self.assertIsNone(log.batches[0].number)
        self.assertNotIn("依据2", repr(log))

    def test_structure_break_hides_later_details(self):
        self.seed(3)
        InspectionBatch._writer.filter(number=2).update(item_count=2)
        latest, broken, first = self.log().batches
        self.assertEqual(first.number, 1)
        self.assertTrue(broken.problem)
        self.assertTrue(latest.problem)
        self.assertEqual((latest.actor_id, latest.changes, latest.change_reason), (None, (), ""))

    def test_invalid_selection_cannot_certify_empty_history(self):
        AssetPlanVersion._writer.filter(pk=self.version.pk).update(item_count=9)
        log = self.log()
        self.assertEqual((log.number, log.problem, log.batches), (None, "plan_inconsistent", ()))

    def test_invalid_selection_hides_existing_history(self):
        self.seed()
        AssetPlanVersion._writer.filter(pk=self.version.pk).update(item_count=9)
        log = self.log()
        self.assertEqual((log.number, log.problem), (None, "plan_inconsistent"))
        self.assertNotIn("依据1", repr(log))
