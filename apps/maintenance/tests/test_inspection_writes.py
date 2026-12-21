from datetime import timedelta
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection
from django.test import TestCase

from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_inspections import TriggerChange as C
from apps.maintenance.asset_plan_triggers import save_triggers
from apps.maintenance.models import (
    ApplicabilityReview, AssetPlanVersion, InspectionBatch, InspectionCounter, InspectionEntry,
)
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.inspection_fixtures import InspectionFixture
from apps.maintenance.tests.test_trigger_rules import TIME


class InspectionWriteTests(InspectionFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.applicable(self.o)
        self.daily_change = C(self.o, "save", TIME)

    def counts(self):
        return (InspectionBatch.objects.count(), InspectionEntry.objects.count(),
                tuple(InspectionCounter.objects.values_list("number", flat=True)))

    def refused(self, *changes, code="invalid_trigger", **kwargs):
        before = self.counts()
        with self.assertRaises(ValidationError) as caught:
            self.inspect_save(*changes, **kwargs)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(self.counts(), before)
        return caught.exception.params

    def test_reassert_one(self):
        self.add_other()
        self.applicable(self.o, self.other_o)
        shift = dict(TIME, rule="shift", shift="A", shift_basis="交班前")
        first = self.inspect_save(C(self.o, "save", {"basis": "手册"}), C(self.other_o, "save", shift))
        self.assertEqual((first.number, first.items[0].missing), (1, ("first_due", "calendar")))
        self.assertEqual(InspectionBatch.objects.get().change_reason, "核对")
        self.applicable(self.m, expected=1)
        second = self.inspect_save(C(self.o, "save", TIME), number=1, review=2)
        self.assertEqual(second.items[1], first.items[1])
        self.applicable(self.o, expected=2)
        self.refused(C(self.o, "save", TIME), number=2, review=3)
        new = self.inspect_save(C(self.other_o, "save", dict(shift, shift="B")), number=2, review=3)
        self.assertEqual(tuple(r.state for r in new.items), ("reconfirm_required", "filled"))
        confirmed = self.inspect_save(C(self.o, "reconfirm", TIME), number=3, review=3)
        self.assertEqual((confirmed.items[0].state, confirmed.items[0].last.origin.number), ("filled", 3))

    def test_drop_fields_explicitly(self):
        self.inspect_save(self.daily_change)
        self.refused(C(self.o, "save", {"calendar": "X"}), number=1)
        self.refused(self.daily_change, number=1)
        changed = C(self.o, "save", {"calendar": "X"}, ("basis", "first_due"))
        self.assertEqual(self.inspect_save(changed, number=1).items[0].missing, ("first_due", "basis"))

    def test_cleared_then_applicable(self):
        self.inspect_save(self.daily_change)
        self.applicable(self.o, expected=1)
        clear = C(self.o, "clear", {})
        self.inspect_save(clear, number=1, review=2)
        self.review(Judgment(self.o, "excluded", "改判"), expected_number=2)
        self.refused(self.daily_change, review=3, number=2)
        self.applicable(self.o, expected=3)
        self.refused(clear, number=2, review=4)
        self.assertEqual(self.inspect_save(self.daily_change, number=2, review=4).items[0].state, "filled")

    def test_restored_requires_confirmation(self):
        self.inspect_save(self.daily_change)
        self.review(Judgment(self.o, "excluded", "改判"), expected_number=1)
        self.applicable(self.o, expected=2)
        self.refused(self.daily_change, number=1, review=3)
        view = self.inspect_save(C(self.o, "reconfirm", dict(TIME, basis="新依据")), number=1, review=3)
        self.assertEqual(dict(view.items[0].values)["basis"], "新依据")

    def test_mixed_batch(self):
        old = self.o
        foreign = self.make_asset("foreign")
        self.save(self.both, asset_id=foreign.pk)
        other = AssetPlanVersion.objects.get(plan__asset=foreign).items.last().pk
        self.add_other()
        self.applicable(self.o, self.m)
        valid = C(self.o, "save", TIME)
        for pk in (old, other, self.other_o, self.o, self.m, True, None, 9999999):
            params = self.refused(valid, C(pk, "save", TIME))
            self.assertEqual(params["path"], "changes[1].plan_item_id")
        self.refused(valid, None)
        self.refused()
        self.refused(C(self.o, "save", {"rule": "dual"}))
        self.assert_error("invalid_trigger", save_triggers, self.asset.pk, draft_number=2, expected_review_number=1,
                          expected_number=0, changes=(valid,), actor=self.actor, change_reason="复核")

    def test_no_cross_increment(self):
        self.applicable(self.m, expected=1)
        maintenance = save_triggers(self.asset.pk, draft_number=1, expected_review_number=2, expected_number=0,
                                    changes=(C(self.m, "save", TIME),), actor=self.actor, change_reason="维护")
        inspections = self.inspect_save(self.daily_change, review=2)
        self.assertEqual((maintenance.number, inspections.number, self.view().number), (1, 1, 1))

    def test_stale(self):
        self.inspect_save(self.daily_change)
        self.applicable(self.m, expected=1)
        params = self.refused(self.daily_change, code="inspection_conflict")
        self.assertEqual(params, {"draft_number": 1, "review_number": 2, "number": 1})
        self.save(self.both, expected_number=1)
        self.refused(self.daily_change, code="inspection_conflict", number=1, review=2)

    def test_invalid_request(self):
        for key in ("draft_number", "expected_review_number", "expected_number"):
            self.refused(self.daily_change, code="invalid_number", **{key: True})
        self.refused(self.daily_change, change_reason="  ")
        self.refused(self.daily_change, actor=type(self.actor)(), code="invalid_actor")
        type(self.peer).objects.filter(pk=self.peer.pk).update(is_active=False)
        self.refused(self.daily_change, code="invalid_actor")

    def test_atomic(self):
        def fail(execute, sql, params, many, context):
            if sql.startswith(("INSERT", "UPDATE")) and "maintenance_inspectioncounter" in sql:
                raise DatabaseError("counter failure")
            return execute(sql, params, many, context)

        for n, change in enumerate((self.daily_change, C(self.o, "clear", {}))):
            before = self.counts()
            with connection.execute_wrapper(fail), self.assertRaises(DatabaseError):
                self.inspect_save(change, number=n)
            self.assertEqual(self.counts(), before)
            self.assertEqual(self.inspect_save(change, number=n).number, n + 1)

    def test_clock_and_limit(self):
        stamp = ApplicabilityReview.objects.get().created_at
        with patch("django.utils.timezone.now", return_value=stamp - timedelta(seconds=1)):
            self.refused(self.daily_change, code="inspection_time_conflict")
        self.inspect_save(self.daily_change)
        InspectionCounter._writer.update(number=2**31 - 1)
        self.refused(self.daily_change, number=2**31 - 1, code="inspection_number_exhausted")

    def test_damaged_counter_is_not_a_refresh_hint(self):
        self.inspect_save(self.daily_change)
        InspectionCounter._writer.all().delete()
        self.refused(self.daily_change, number=1, code="inspection_inconsistent")

    def test_damaged_row_is_isolated(self):
        self.add_other()
        self.applicable(self.o, self.other_o)
        self.inspect_save(C(self.o, "save", TIME))
        InspectionEntry._writer.update(parameters={"rule": "bad"})
        other = C(self.other_o, "save", {"rule": "shift"})
        self.refused(other, C(self.o, "clear", {}), code="inspection_inconsistent", number=1)
        self.assertEqual(self.inspect_save(other, number=1).items[1].state, "partial")

    def test_replaced(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="修订")
        self.submit(2)
        self.inspect_save(self.daily_change)
        self.resolve(2, passed=False)
        self.inspect_save(C(self.o, "clear", {}), number=1)
        copy_template_draft(self.key, number=2, actor=self.actor, reason="修订")
        self.submit(3)
        self.resolve(3)
        self.refused(self.daily_change, number=2, code="inspection_stale_template")
