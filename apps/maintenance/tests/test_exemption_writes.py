from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection
from django.test import TestCase
from django.utils import timezone

from apps.maintenance import asset_maintenance_exemption as service
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.models import (
    ApplicabilityItem, ApplicabilityReview, AssetPlanVersion, ExemptionCounter, ExemptionRecord, TemplateDecision,
)
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.test_asset_plan_applicability import ApplicabilityFixture
from apps.workorders.models import WorkOrder


class ExemptionFixture(ApplicabilityFixture):
    def setUp(self):
        super().setUp()
        self.exclude = Judgment(self.m, "excluded", "无此部件")
        self.review(self.exclude)

    def write(self, action="record", number=0, review=1, **options):
        values = dict(draft_number=1, expected_review_number=review, expected_number=number,
                      actor=self.peer, change_reason=" 核对配置 ")
        if action != "withdraw":
            values.update(reason=" 仅需点检 ", reference=" X-17 ")
        return service.save_exemption(self.asset.pk, action=action, **(values | options))

    def view(self, **kwargs):
        return service.read_exemption(self.asset.pk, **kwargs)

    def log(self):
        return service.exemption_history(self.asset.pk)

    def refused(self, code, *args, **kwargs):
        before = (ExemptionRecord.objects.count(), list(ExemptionCounter.objects.values_list("number", flat=True)))
        with self.assertRaises(ValidationError) as caught:
            self.write(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual((ExemptionRecord.objects.count(), list(
            ExemptionCounter.objects.values_list("number", flat=True))), before)
        return caught.exception.params


class WriteTests(ExemptionFixture, TestCase):
    def test_lifecycle(self):
        self.refused("invalid_action", "withdraw")
        first = self.write()
        self.assertEqual(first, self.view())
        self.assertEqual(first.current.reason, "仅需点检")
        self.assertEqual((first.current.reference, first.current.change_reason), ("X-17", "核对配置"))
        self.assertEqual(first.current.actor_id, self.peer.pk)
        self.assertTrue(timezone.is_aware(first.current.created_at))
        self.refused("invalid_action", "record", 1)
        self.refused("invalid_action", "reconfirm", 1)
        self.review(Judgment(self.o, "applicable", "操作卡"), expected_number=1)
        self.assertEqual(self.view().current, first.current)
        second = self.write("correct", 1, 2, reference="X-18")
        self.assertEqual((second.current.reference, second.current.review_number), ("X-18", 2))
        self.review(self.exclude, expected_number=2)
        self.refused("invalid_action", "correct", 2, 3)
        third = self.write("reconfirm", 2, 3, reference="X-18")
        self.assertEqual(third.current.excluded[0].origin.number, 3)
        self.refused("invalid_text", "withdraw", 3, 3, reason="新理由")
        fourth = self.write("withdraw", 3, 3)
        self.assertEqual((fourth.current, fourth.state, fourth.latest.reference), (None, "withdrawn", ""))
        self.refused("invalid_action", "withdraw", 4, 3)
        self.refused("invalid_action", "correct", 4, 3)
        self.refused("invalid_text", "record", 4, 3, reference="")
        fifth = self.write("record", 4, 3, reason="新核对")
        self.assertEqual((fifth.number, fifth.current.previous_number), (5, 4))
        events = self.log().entries
        self.assertEqual([e.number for e in events], [5, 4, 3, 2, 1])
        self.assertEqual([e.record.review_number for e in events], [3, 3, 3, 2, 1])
        self.assertEqual(events[-1].record, first.current)
        self.assertEqual(self.read().items[1].status, "applicable")
        self.assertEqual(self.counts(), (1, 1, 2, 2))
        self.assertFalse(WorkOrder.objects.exists())

    def test_validation(self):
        for field in ("draft_number", "expected_number", "expected_review_number"):
            for value in (None, -1, 2**31, "1", True, 1.0):
                params = self.refused("invalid_number", **{field: value})
                self.assertEqual(params["path"], field)
        self.refused("invalid_number", draft_number=0)
        for field in ("reason", "reference", "change_reason"):
            for value in (None, 7, "  ", "", "a\x00b"):
                params = self.refused("invalid_text", **{field: value})
                self.assertEqual(params["path"], field)
        for action in (None, [], "approve"):
            self.refused("invalid_action", action)
        type(self.actor).objects.filter(pk=self.peer.pk).delete()
        for actor in (None, self.peer, type(self.actor)()):
            self.refused("invalid_actor", actor=actor)

    def test_conflict(self):
        self.write()
        self.assertEqual(self.refused("exemption_conflict"), {"draft_number": 1, "review_number": 1, "number": 1})
        self.review(Judgment(self.o, "pending", "补充"), expected_number=1)
        self.assertEqual(self.refused("exemption_conflict", "correct", 1),
                         {"draft_number": 1, "review_number": 2, "number": 1})
        self.assertEqual(self.view().state, "recorded")
        self.write("withdraw", 1, 2)
        self.save(self.both, expected_number=1)
        self.assertEqual(self.refused("exemption_conflict", "record", 2, 2),
                         {"draft_number": 2, "review_number": 0, "number": 0})
        self.assertEqual(self.view().previous.state, "withdrawn")
        self.assertEqual(self.view().previous.latest.reason, "")
        self.refused("exemption_ineligible", draft_number=2, review=0)

    def test_operator_only_and_renumber(self):
        self.save(replace(self.choice, item_ids=(self.daily,)), expected_number=1)
        first = self.write(draft_number=2, review=0)
        self.assertIsNone(ExemptionRecord.objects.get().review_id)
        self.assertEqual(first.current.excluded, ())
        self.asset.asset_code = "重编号"
        self.asset.save()
        self.peer.username = "改名"
        self.peer.save()
        self.review(Judgment(first.operator_pending[0].plan_item_id, "excluded", "核实"), draft_number=2)
        self.assertEqual(self.view().current, first.current)
        self.assertEqual(self.view().operator_pending, ())
        self.assertEqual(self.view().asset.asset_code, "重编号")
        self.assert_error("exemption_not_found", service.read_exemption_record, self.asset.pk,
                          draft_number=1, number=1)
        for number in (True, 1.0, -1, 0, 2, 2**31):
            self.assert_error("exemption_not_found", service.read_exemption_record, self.asset.pk, number=number)

    def test_blocked_then_excluded_again(self):
        self.write()
        self.review(Judgment(self.m, "applicable", "现场"), expected_number=1)
        for action in ("record", "correct", "reconfirm"):
            self.refused("exemption_ineligible", action, 1, 2)
        self.review(self.exclude, expected_number=2)
        self.assertEqual(self.view().state, "reconfirm_required")
        self.review(Judgment(self.m, "pending"), expected_number=3)
        self.refused("exemption_ineligible", "reconfirm", 1, 4)
        self.assertEqual(self.write("withdraw", 1, 4).state, "withdrawn")
        self.assertEqual(self.read().items[0].status, "pending")

    def test_template_approval_blocks_even_withdrawal(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="更新")
        self.submit(2)
        self.write()
        self.resolve(2)
        self.assertEqual(self.view().state, "template_replaced")
        self.assertIsNone(self.view().current)
        self.assertEqual(self.log().entries[0].record.reason, "仅需点检")
        self.refused("exemption_stale_template", "withdraw", 1)
        TemplateDecision._writer.update(reference=" ")
        self.refused("plan_inconsistent", "correct", 1)
        self.assertTrue(self.log().entries[0].problem)

    def test_atomic_counter(self):
        def fail_counter(execute, sql, params, many, context):
            if sql.startswith(("UPDATE", "INSERT")) and "maintenance_exemptioncounter" in sql:
                raise DatabaseError("counter failure")
            return execute(sql, params, many, context)

        for n, action in enumerate(("record", "correct")):
            with connection.execute_wrapper(fail_counter), self.assertRaises(DatabaseError):
                self.write(action, n)
            self.assertEqual(ExemptionRecord.objects.count(), n)
            self.assertEqual(self.view().number, n)
            self.assertEqual(self.write(action, n).number, n + 1)

    def test_time(self):
        before = ApplicabilityReview.objects.get().created_at - timedelta(microseconds=1)
        with patch("django.utils.timezone.now", return_value=before):
            self.refused("exemption_time_conflict")
        at = self.write().current.created_at
        with patch("django.utils.timezone.now", return_value=at - timedelta(microseconds=1)):
            self.refused("exemption_time_conflict", "withdraw", 1)
        with patch("django.utils.timezone.now", return_value=at):
            self.assertEqual(self.write("correct", 1).number, 2)

    def test_tail_loss_never_reuses_a_number(self):
        self.write()
        self.write("withdraw", 1)
        ExemptionRecord._writer.filter(number=2).delete()
        self.refused("exemption_inconsistent", "record", 2)
        ExemptionCounter._writer.all().delete()
        self.refused("exemption_inconsistent")
        self.assertEqual(self.view().state, "damaged")

    def test_counter_limit(self):
        self.write()
        ExemptionCounter._writer.update(number=2**31 - 1)
        self.refused("exemption_number_exhausted", "correct", 2**31 - 1)

    def test_wrong_review_never_discloses_reason(self):
        self.write()
        other = self.make_asset("B")
        self.save(self.both, asset_id=other.pk)
        foreign = AssetPlanVersion.objects.get(plan__asset=other)
        other_review, = ApplicabilityReview._writer.bulk_create([ApplicabilityReview(
            version=foreign, number=1, actor=self.peer, reason="其他", item_count=2,
        )])
        ExemptionRecord._writer.update(review=other_review)
        self.assertIsNone(self.log().entries[0].record)
        self.refused("exemption_inconsistent", "correct", 1)

    def damage_origin(self):
        ApplicabilityItem._writer.filter(review__number=1, plan_item_id=self.m).update(note="")

    def test_damaged_dependencies(self):
        self.write()
        self.review(Judgment(self.o, "pending"), expected_number=1)
        self.write("correct", 1, 2)
        self.review(self.exclude, expected_number=2)
        self.damage_origin()
        self.refused("exemption_inconsistent", "reconfirm", 2, 3)

    def test_correct_after_independent_reconfirmation(self):
        self.write()
        self.review(self.exclude, expected_number=1)
        self.write("reconfirm", 1, 2)
        self.damage_origin()
        self.assertEqual(self.write("correct", 2, 2).number, 3)
        self.assertTrue(self.log().entries[-1].problem)

    def test_new_record_after_independent_withdrawal(self):
        self.write()
        self.write("withdraw", 1)
        self.review(self.exclude, expected_number=1)
        self.damage_origin()
        self.assertEqual(self.write("record", 2, 2).number, 3)
        self.assertTrue(self.log().entries[-1].problem)

    def test_withdrawal_does_not_rely_on_old_review_text(self):
        self.write()
        self.write("withdraw", 1)
        self.review(self.exclude, expected_number=1)
        ApplicabilityReview._writer.filter(number=1).update(reason=" ")
        self.assertEqual(self.view().state, "withdrawn")
        withdrawal, original = self.log().entries
        self.assertTrue(original.problem)
        self.assertEqual(withdrawal.record.change_reason, "核对配置")
        self.assertEqual(self.write("record", 2, 2).number, 3)

    def test_proven_action_contradiction_breaks_the_chain(self):
        self.write()
        self.write("correct", 1)
        self.write("correct", 2)
        ExemptionRecord._writer.filter(number=2).update(action="reconfirm")
        self.assertTrue(self.log().entries[1].problem)
        self.assertEqual(self.view().state, "damaged")
        self.assertIsNone(self.view().current)
        self.refused("exemption_inconsistent", "correct", 3)

    def test_disabled_actor_cannot_append_even_with_a_stale_user_object(self):
        self.write()
        type(self.peer).objects.filter(pk=self.peer.pk).update(is_active=False)
        self.refused("invalid_actor", "withdraw", 1)
        self.assertEqual(self.view().current.actor_id, self.peer.pk)
        self.assertEqual(self.write("withdraw", 1, actor=self.actor).state, "withdrawn")
