from dataclasses import replace

from django.core.exceptions import ValidationError
from django.db import transaction
from django.test import TestCase

from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_triggers import TriggerChange as C
from apps.maintenance.models import AssetPlanVersion, PlanReviewCounter
from apps.maintenance.tests.simulation_fixtures import SimulationFixture
from apps.maintenance.tests import test_asset_plan_selection as selection
from apps.maintenance.tests.test_trigger_rules import TIME


class EditorCases(SimulationFixture):
    def editor(self, name):
        if name == "exemption":
            self.review(Judgment(self.m, "excluded", "无需维护"), Judgment(self.o, "excluded", "免检"))
            self.exempt()
            return lambda **kw: self.exempt(action="correct", expected_number=1, reference="X2", **kw)
        self.applicable(self.m, self.o)
        self.maintain()
        self.inspect_save(C(self.o, "save", TIME))
        return {
            "draft": lambda **kw: self.save(self.choice, expected_number=1, **kw),
            "review": lambda **kw: self.review(Judgment(self.o, "applicable", "复查"), expected_number=1, **kw),
            "maintenance": lambda **kw: self.maintain(C(self.m, "save", dict(TIME, basis="M")), number=1, **kw),
            "inspection": lambda **kw: self.inspect_save(C(self.o, "save", dict(TIME, basis="O")), number=1, **kw),
        }[name]


EDITORS = ("draft", "review", "maintenance", "inspection", "exemption")


class EditTests(EditorCases, TestCase):
    def check_all(self, state=None, *, disable=False, expected=None, damaged=False):
        codes = []
        for name in EDITORS:
            with self.subTest(name=name), transaction.atomic():
                write = self.editor(name)
                if state:
                    self.seed_round(state)
                if damaged:
                    PlanReviewCounter._writer.update(number=3)
                if disable:
                    type(self.peer).objects.filter(pk=self.peer.pk).update(is_active=False)
                before = selection.SelectionQueryTests.business_rows()
                try:
                    write(actor=self.peer, **({} if expected is None else dict(expected_round=expected)))
                except ValidationError as exc:
                    self.assertEqual(selection.SelectionQueryTests.business_rows(), before)
                    codes.append(exc.code)
                else:
                    codes.append("saved")
                transaction.set_rollback(True)
        return codes

    def test_all_pending(self):
        self.assertEqual(self.check_all("pending"), ["simulation_locked"] * 5)

    def test_no_side_effects(self):
        self.assertEqual(self.check_all("checked", damaged=True), ["simulation_inconsistent"] * 5)

    def test_delayed_edit(self):
        self.assertEqual(self.check_all(), ["saved"] * 5)
        for state in ("returned", "checked"):
            self.assertEqual(self.check_all(state), ["simulation_conflict"] * 5)
            self.assertEqual(self.check_all(state, expected=1), ["saved"] * 5)

    def test_disabled_editor(self):
        self.assertEqual(self.check_all(disable=True), ["saved", "saved"] + ["invalid_actor"] * 3)

    def test_reordered_after_return(self):
        self.ready()
        self.seed_round("returned")
        for choices in ((self.extra, self.both), (self.both, self.extra),
                        (replace(self.both, item_ids=(self.daily, self.weekly)), self.extra)):
            self.assertEqual(self.error_code(self.save, *choices, expected_number=2, expected_round=1, reason="新理由"),
                             "simulation_selection_unchanged")

    def test_other_device_and_legacy_first_save(self):
        self.save(self.both, expected_number=1)
        self.version = AssetPlanVersion.objects.get(number=2)
        self.m, self.o = self.version.items.order_by("position").values_list("pk", flat=True)
        self.applicable(self.m, self.o)
        self.maintain()
        self.inspect_save(C(self.o, "save", TIME))
        self.seed_round()
        self.assertEqual(self.save(self.choice, asset_id=self.make_asset("B").pk).summary.number, 1)
