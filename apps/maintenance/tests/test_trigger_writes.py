from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection
from django.test import TestCase

from apps.maintenance import asset_plan_triggers as service
from apps.maintenance.asset_maintenance_exemption import read_exemption
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.models import (
    ApplicabilityItem, ApplicabilityReview, TriggerBatch, TriggerCounter, TriggerEntry,
)
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.test_asset_plan_triggers import TriggerFixture
from apps.maintenance.tests.test_trigger_rules import FIRST, TIME
from apps.workorders.models import WorkOrder


class WriteFixture(TriggerFixture):
    def setUp(self):
        super().setUp()
        self.applicable(self.m)
        self.week = service.TriggerChange(self.m, "save", {"basis": "手册"})

    def write(self, *changes, number=0, expected=1, **kwargs):
        options = dict(draft_number=self.version.number, expected_review_number=expected, expected_number=number,
                       actor=self.peer, change_reason=" 核对 ", changes=changes or (self.week,))
        return service.save_triggers(self.asset.pk, **(options | kwargs))

    def refused(self, code, *changes, **kwargs):
        def counts():
            return (TriggerBatch.objects.count(), TriggerEntry.objects.count(),
                    list(TriggerCounter.objects.values_list("number", flat=True)))
        before = counts()
        with self.assertRaises(ValidationError) as caught:
            self.write(*changes, **kwargs)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(before, counts())
        return caught.exception.params


class WriteTests(WriteFixture, TestCase):
    def test_partial_batch_and_correction(self):
        self.expanded()
        self.applicable(self.month, self.other)
        dual = dict(rule="dual", unit="hours", threshold=500)
        other = dict(rule="calendar", frequency="quarterly")
        c = service.TriggerChange
        result = self.write(c(self.month, "save", dual), c(self.other, "save", other))
        self.assertEqual(result, self.view())
        self.assertIn("baseline", result.items[1].missing)
        self.assertEqual(dict(result.items[1].values)["frequency"], "monthly")
        self.assertEqual((result.number, TriggerEntry.objects.count()), (1, 2))
        self.applicable(self.o, expected=1)
        after = self.write(c(self.other, "save", other | TIME), number=1, expected=2, actor=self.actor)
        self.assertEqual(after.items[1], result.items[1])
        self.assertEqual((after.items[2].state, after.items[2].external), ("filled", ("calendar",)))
        self.applicable(self.month, expected=2)
        new = dual | dict(baseline=0, sampled_at=FIRST, source="表")
        view = self.write(c(self.month, "reconfirm", new), number=2, expected=3)
        self.assertEqual((view.number, view.items[1].state, view.items[2].state), (3, "partial", "filled"))
        self.assertNotIn("baseline", view.items[1].missing)
        self.assertEqual(TriggerBatch.objects.get(number=3).change_reason, "核对")
        self.assertEqual(self.view(number=1).items[2].state, "partial")

    def test_reconfirm_or_clear(self):
        c = service.TriggerChange
        self.write()
        self.applicable(self.m, expected=1)
        self.refused("invalid_trigger", c(self.m, "save", TIME), number=1, expected=2)
        same = c(self.m, "reconfirm", self.week.values)
        self.assertEqual(self.write(same, number=1, expected=2).items[0].state, "partial")
        self.review(Judgment(self.m, "excluded", "不做"), expected_number=2)
        self.assertFalse(self.view().items[0].values)
        self.assertTrue(read_exemption(self.asset.pk).can_record)
        self.applicable(self.m, expected=3)
        self.assertEqual(self.view().items[0].state, "reconfirm_required")
        partial = c(self.m, "reconfirm", dict(calendar="A"), ("basis",))
        self.assertIn("basis", self.write(partial, number=2, expected=4).items[0].missing)
        self.applicable(self.m, expected=4)
        clear = c(self.m, "clear", {})
        self.assertEqual(self.write(clear, number=3, expected=5).items[0].state, "empty")
        self.refused("invalid_trigger", clear, number=4, expected=5)
        self.assertEqual(self.write(number=4, expected=5).number, 5)

    def test_operator_refresh(self):
        before = self.write()
        self.applicable(self.o, expected=1)
        self.assertEqual(self.refused("trigger_conflict", number=1),
                         {"draft_number": 1, "review_number": 2, "number": 1})
        self.assertEqual(before.items, self.view().items)
        self.assertEqual(self.write(service.TriggerChange(self.m, "save", TIME), number=1, expected=2).number, 2)

    def test_invalid_batch_is_atomic(self):
        self.expanded()
        self.applicable(self.month, self.other)
        c = service.TriggerChange
        first = c(self.month, "save", TIME)
        for pk in (self.week.plan_item_id, self.o, self.month, self.m, True, -1, 1.0, "1", None):
            params = self.refused("invalid_trigger", first, c(pk, "save", TIME))
            self.assertEqual(params["path"], "changes[1].plan_item_id")
        invalid = c(self.other, "save", {"rule": "runtime", "threshold": -1})
        self.assertEqual(self.refused("invalid_trigger", first, invalid)["path"], "changes[1].threshold")
        self.refused("invalid_trigger", changes=())
        self.refused("invalid_trigger", first, None)

    def test_counter_rollback(self):
        def fail(execute, sql, params, many, context):
            if sql.startswith(("INSERT", "UPDATE")) and "maintenance_triggercounter" in sql:
                raise DatabaseError("counter failure")
            return execute(sql, params, many, context)

        for number, change in enumerate((self.week, service.TriggerChange(self.m, "save", TIME))):
            with connection.execute_wrapper(fail), self.assertRaises(DatabaseError):
                self.write(change, number=number)
            self.assertEqual((self.view().number, TriggerBatch.objects.count(), TriggerEntry.objects.count()),
                             (number, number, number))
            self.assertEqual(self.write(change, number=number).number, number + 1)

    def test_clock_boundaries(self):
        start = ApplicabilityReview.objects.get().created_at
        with patch("django.utils.timezone.now", return_value=start - timedelta(microseconds=1)):
            self.refused("trigger_time_conflict")
        self.write()
        at = TriggerBatch.objects.get().created_at
        clear = service.TriggerChange(self.m, "clear", {})
        with patch("django.utils.timezone.now", return_value=at - timedelta(microseconds=1)):
            self.refused("trigger_time_conflict", clear, number=1)
        with patch("django.utils.timezone.now", return_value=at):
            self.assertEqual(self.write(clear, number=1).number, 2)

    def test_damaged_item_cannot_be_bypassed(self):
        self.expanded()
        self.applicable(self.month, self.other)
        c = service.TriggerChange
        self.write(c(self.month, "save", TIME))
        self.applicable(self.month, expected=1)
        ApplicabilityItem._writer.filter(review__number=1, plan_item_id=self.month).update(note="")
        valid = c(self.other, "save", {"rule": "shift"})
        for act, data in (("clear", {}), ("save", TIME), ("reconfirm", TIME)):
            self.refused("trigger_inconsistent", valid, c(self.month, act, data), number=1, expected=2)
        self.assertEqual(self.write(valid, number=1, expected=2).number, 2)
        TriggerEntry._writer.filter(plan_item_id=self.other).delete()
        self.refused("trigger_inconsistent", valid, number=2, expected=2)

    def test_account_reason_and_numbers(self):
        for field in ("draft_number", "expected_number", "expected_review_number"):
            for value in (-1, True, None, 1.0, "1", 2**31):
                self.refused("invalid_number", **{field: value})
        self.refused("invalid_number", draft_number=0)
        for bad in (None, " ", "a\x00b"):
            self.refused("invalid_trigger", change_reason=bad)
        type(self.peer).objects.filter(pk=self.peer.pk).update(is_active=False)
        self.refused("invalid_actor")
        type(self.peer).objects.filter(pk=self.peer.pk).delete()
        self.refused("invalid_actor")
        self.write(actor=self.actor)
        TriggerCounter._writer.update(number=2**31 - 1)
        self.refused("trigger_number_exhausted", actor=self.actor, number=2**31 - 1)

    def test_replacement_and_expired_draft(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.submit(2)
        self.resolve(2)
        self.refused("trigger_stale_template")
        self.save(replace(self.both, number=2), expected_number=1)
        self.assertEqual(self.refused("trigger_conflict"), {"draft_number": 2, "review_number": 0, "number": 0})

    def test_no_side_effects(self):
        before = read_exemption(self.asset.pk)
        self.write()
        self.write(service.TriggerChange(self.m, "clear", {}), number=1)
        self.assertEqual(read_exemption(self.asset.pk), before)
        self.assertEqual(self.counts(), (1, 1, 2, 2))
        self.assertFalse(WorkOrder.objects.exists())

    def test_dst_gap_cannot_poison_configuration(self):
        zone = ZoneInfo("America/New_York")
        skipped = datetime(2026, 3, 8, 2, 30, tzinfo=zone)
        for values, field in ((dict(first_due=skipped), "first_due"),
                              (dict(rule="dual", sampled_at=skipped), "sampled_at")):
            params = self.refused("invalid_trigger", service.TriggerChange(self.m, "save", values))
            self.assertEqual(params["path"], f"changes[0].{field}")
        for fold in (0, 1):
            instant = datetime(2026, 11, 1, 1, 30, tzinfo=zone, fold=fold)
            result = self.write(service.TriggerChange(self.m, "save", dict(first_due=instant)), number=fold)
            self.assertEqual(dict(result.items[0].values)["first_due"].fold, fold)
            self.assertEqual(result, self.view())

    def test_invalid_remove_identifies_the_field_to_correct(self):
        change = service.TriggerChange(self.m, "save", TIME, remove="basis")
        self.assertEqual(self.refused("invalid_trigger", change)["path"], "changes[0].remove")
