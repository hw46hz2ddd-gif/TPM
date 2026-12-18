from dataclasses import replace

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.maintenance.asset_maintenance_exemption import (
    exemption_history, read_exemption, read_exemption_record, save_exemption,
)
from apps.maintenance.asset_plan_applicability import Judgment, save_applicability
from apps.maintenance.models import (
    ApplicabilityItem, ApplicabilityReview, AssetPlanVersion, ExemptionCounter, ExemptionRecord,
)
from apps.maintenance.tests.test_asset_plan_applicability import ApplicabilityFixture


class HistoryTests(ApplicabilityFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.exclude = Judgment(self.m, "excluded", "无此部件")
        self.review(self.exclude)
        self.first_event = self.event("record")

    def event(self, action):
        previous = ExemptionRecord.objects.order_by("-number").first()
        number = previous.number + 1 if previous else 1
        review = ApplicabilityReview.objects.order_by("-number").first()
        event, = ExemptionRecord._writer.bulk_create([ExemptionRecord(
            version=self.version, asset_uuid=self.asset.pk, draft_number=1, number=number,
            review=review, review_number=review.number, previous=previous, action=action,
            actor=self.peer, reason="" if action == "withdraw" else f"设备依据 {number}",
            reference="" if action == "withdraw" else "手册", change_reason="核对",
        )])
        if previous:
            ExemptionCounter._writer.update(number=number)
        else:
            ExemptionCounter._writer.bulk_create([ExemptionCounter(version=self.version, number=1)])
        return event

    def view(self):
        return read_exemption(self.asset.pk)

    def test_basis(self):
        self.review(Judgment(self.o, "pending", "核对"), expected_number=1)
        result = self.view()
        self.assertEqual((result.state, result.number, result.review_number), ("recorded", 1, 2))
        self.assertEqual(result.current.excluded[0].origin.actor_id, self.actor.pk)
        self.assertEqual(result.current.actor_id, self.peer.pk)
        self.event("correct")
        self.review(self.exclude, expected_number=2)
        self.assertEqual(self.view().state, "reconfirm_required")
        self.assertIsNone(self.view().current)
        self.assertEqual(self.view().latest.review_number, 2)

    def test_adjacent_draft(self):
        self.save(self.both, expected_number=1)
        second = self.view()
        self.assertEqual((second.number, second.state), (0, "unrecorded"))
        self.assertEqual((second.previous.draft_number, second.previous.latest.reason), (1, "设备依据 1"))
        self.save(self.both, expected_number=2)
        third = self.view()
        self.assertEqual((third.previous.draft_number, third.previous.latest), (2, None))

    def test_damaged_previous_is_only_a_comparison_problem(self):
        self.save(replace(self.choice, item_ids=(self.daily,)), expected_number=1)
        ExemptionCounter._writer.all().delete()
        result = self.view()
        self.assertEqual(result.previous.state, "unavailable")
        self.assertTrue(result.can_record)
        self.assertIsNone(result.previous.latest)

    def test_no_counter_or_broken_link_blocks_current(self):
        self.event("correct")
        third = self.event("correct")
        ExemptionRecord._writer.filter(pk=third.pk).update(previous=self.first_event)
        self.assertEqual(self.view().state, "damaged")
        self.assertIsNone(self.view().current)
        self.assertFalse(self.view().can_record)

    def test_operator_history_is_not_a_maintenance_dependency(self):
        self.review(Judgment(self.o, "pending", "核对"), expected_number=1)
        ApplicabilityItem._writer.filter(review__number=1, plan_item_id=self.o).delete()
        self.assertEqual(self.view().state, "recorded")

    def test_missing_tail(self):
        last = self.event("withdraw")
        ExemptionRecord._writer.filter(pk=last.pk).delete()
        self.assertEqual(self.view().state, "damaged")
        self.assertFalse(self.view().can_record)
        self.assertIsNone(self.view().current)
        self.assertEqual(self.log().missing_ranges, ((2, 2),))
        self.assertEqual(self.detail(1).reason, "设备依据 1")
        self.assert_error("exemption_not_found", self.detail, 2)

    def test_huge_gap_and_missing_counter(self):
        ExemptionCounter._writer.update(number=2**31 - 1)
        self.assertEqual(self.view().state, "damaged")
        self.assertEqual(self.log().missing_ranges, ((2, 2**31 - 1),))
        ExemptionCounter._writer.all().delete()
        self.assertEqual(self.view().state, "damaged")
        self.assertIsNone(self.view().latest)

    def test_moved_record(self):
        other = self.make_asset("B")
        self.save(self.both, asset_id=other.pk)
        foreign = AssetPlanVersion.objects.get(plan__asset=other)
        ExemptionRecord._writer.update(version=foreign)
        for asset in (self.asset, other):
            self.assertEqual(read_exemption(asset.pk).state, "damaged")
            entry, = self.log(asset.pk).entries
            self.assertIsNone(entry.record)
            self.assertEqual(entry.number, 1)
            self.assertTrue(entry.problem)

    def test_independent_decisions(self):
        self.review(self.exclude, expected_number=1)
        self.event("reconfirm")
        self.damage_origin()
        self.assertEqual(self.view().state, "recorded")
        self.assertEqual(self.detail(2).excluded[0].origin.number, 2)
        self.assertTrue(self.log().entries[-1].problem)
        self.assert_error("exemption_inconsistent", self.detail, 1)

    def test_withdrawal_survives_damaged_target(self):
        self.event("withdraw")
        self.review(self.exclude, expected_number=1)
        self.damage_origin()
        self.assertEqual(self.view().state, "withdrawn")
        self.assertIsNone(self.view().current)
        self.assertEqual(self.detail(2).action, "withdraw")
        self.assertTrue(self.log().entries[-1].problem)

    def test_inherited_damage_blocks_a_later_correction(self):
        self.review(Judgment(self.o, "pending"), expected_number=1)
        self.event("correct")
        self.review(self.exclude, expected_number=2)
        self.damage_origin()
        self.assertEqual(self.view().state, "damaged")
        self.assertTrue(all(entry.problem for entry in self.log().entries))

    def test_query_growth(self):
        def queries(asset, count):
            with CaptureQueriesContext(connection) as captured:
                self.assertEqual(read_exemption(asset.pk).number, count)
                self.assertEqual(len(exemption_history(asset.pk).entries), count)
            for query in captured:
                self.assertTrue(query["sql"].lstrip().startswith("SELECT "), query)
                self.assertNotIn("FOR UPDATE", query["sql"].upper())
            return len(captured)

        small = queries(self.asset, 1)
        asset = self.make_asset("B")
        daily = self.draft.items[1]
        extra = replace(daily, catalog_item_id=self.catalog_a.items.get(task_id="M-1").pk, steps=daily.steps * 12)
        big = self.publish(replace(self.draft, items=(*self.draft.items, extra)),
                           self.weekly, self.daily, extra.catalog_item_id)
        self.save(big, asset_id=asset.pk)
        items = read_exemption(asset.pk).pending
        self.assertEqual(len(items), 2)
        for index in range(4):
            save_applicability(asset.pk, draft_number=1, expected_number=index, actor=self.actor,
                               changes=tuple(Judgment(item.plan_item_id, "excluded", "不含") for item in items),
                               reason="现场")
            save_exemption(asset.pk, draft_number=1, expected_review_number=index + 1, expected_number=index,
                           action="record" if not index else "reconfirm", actor=self.peer,
                           reason="仅点检", reference="核对表", change_reason="重核")
        self.assertEqual(queries(asset, 4), small)

    def damage_origin(self):
        ApplicabilityItem._writer.filter(review__number=1, plan_item_id=self.m).update(note="")

    def log(self, asset_id=None):
        return exemption_history(asset_id or self.asset.pk)

    def detail(self, number):
        return read_exemption_record(self.asset.pk, number=number)

    def test_foreign_claim_never_becomes_the_local_predecessor(self):
        def submit(asset, number):
            save_exemption(asset.pk, draft_number=1, expected_review_number=0, expected_number=number,
                           action="correct" if number else "record", actor=self.peer, change_reason="核对",
                           reason=asset.asset_code, reference="手册")

        for foreign_first in (True, False):
            with self.subTest(foreign_first=foreign_first):
                local = self.make_asset(f"local-{foreign_first}")
                foreign = self.make_asset(f"foreign-{foreign_first}")
                for asset in (local, foreign):
                    self.save(replace(self.choice, item_ids=(self.daily,)), asset_id=asset.pk)
                for asset in ((foreign, local) if foreign_first else (local, foreign)):
                    submit(asset, 0)
                submit(local, 1)
                ExemptionRecord._writer.filter(asset_uuid=foreign.pk).update(asset_uuid=local.pk)
                self.assertEqual(read_exemption(local.pk).state, "damaged")
                self.assertEqual(read_exemption(foreign.pk).state, "damaged")
                log = self.log(local.pk)
                self.assertEqual([entry.record.number for entry in log.entries if entry.record], [2, 1])
                disputed, = [entry for entry in log.entries if entry.problem]
                self.assertEqual((disputed.number, disputed.record), (1, None))
                for number in (1, 2):
                    self.assertEqual(read_exemption_record(local.pk, number=number).reason, local.asset_code)
                self.assert_error("exemption_inconsistent", submit, local, 2)
