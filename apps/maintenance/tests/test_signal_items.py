from copy import deepcopy
from dataclasses import replace
from importlib.util import find_spec

from django.test import TestCase

from apps.maintenance.asset_plan_activation_gaps import read_plan_activation_gaps
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_triggers import TriggerChange as C
from apps.maintenance.models import ApplicabilityItem, AssetPlanVersion, ExemptionCounter, InspectionCounter, PlanItem, TriggerCounter
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.signal_plan_fixtures import SignalPlanFixture


SIGNAL_FIELDS = ("signal", "source", "condition", "reset")
MAKER_FIELDS = ("document", "revision", "page", "model", "underlying")


class SignalItemTests(SignalPlanFixture, TestCase):
    def current(self):
        return read_plan_activation_gaps(self.asset.pk).current

    def select(self, current=None):
        current = current or self.current()
        self.assertIsNotNone(find_spec("apps.maintenance.signal_items"))
        from apps.maintenance.signal_items import select_signals

        before = deepcopy(current)
        with self.assertNumQueries(0):
            selection = select_signals(current)
        self.assertEqual(current, before)
        return selection

    def tasks(self):
        return tuple(i.gap.task_id for i in self.select().items)

    def test_select_verified_external_signals(self):
        self.signal_draft()
        self.assertEqual(self.current().counts, (0, 5, 4))
        self.assertEqual(self.tasks(), ("M02", "O01", "O02", "M03"))
        selection = self.select()
        self.assertEqual(selection.total, 4)
        self.assertEqual((selection.items[0].key, selection.items[0].owner_key), (("a", "T1", "轴承温度"), "m02"))
        self.assertEqual(tuple(g.code for g in selection.items[-1].dependencies), ("document", "signal"))
        self.inspect_save(C(self.o01, "save", dict(selection.items[-1].gap.values)), number=1)
        self.assertEqual(tuple(g.code for g in self.select().items[1].dependencies), ("document", "signal"))
        self.inspect_save(C(self.o01, "save", {"rule": "calendar"}, SIGNAL_FIELDS + MAKER_FIELDS),
                          C(self.o02, "save", {"rule": "shift"}, SIGNAL_FIELDS), number=2)
        self.maintain(C(self.m02, "save", {"rule": "runtime"}, SIGNAL_FIELDS),
                      C(self.m03, "save", {"rule": "dual"}, SIGNAL_FIELDS + MAKER_FIELDS), number=1)
        self.assertEqual(self.tasks(), ())
        self.assertTrue(any(g.code == "mes_mapping" for g in self.current().gaps))

    def test_pending_or_known_zero(self):
        self.signal_draft(configure=False)
        ids = self.m02, self.o01, self.o02, self.m03
        selections = [self.select()]
        self.applicable(*ids)
        selections.append(self.select())
        self.inspect_save(*(C(pk, "save", {"rule": "calendar"}) for pk in ids[1:3]))
        self.maintain(C(self.m02, "save", {"rule": "manufacturer"}), C(self.m03, "save", {"rule": "runtime"}))
        selections.append(self.select())
        self.maintain(C(self.m02, "save", {"rule": "manufacturer", "underlying": "calendar"}), number=1)
        selections.append(self.select())
        self.assertEqual([(s.total, s.pending) for s in selections],
                         [(None, True), (None, True), (None, True), (0, False)])
        self.maintain(C(self.m02, "save", {"rule": "manufacturer"}, ("underlying",)),
                      C(self.m03, "save", {"rule": "condition"}), number=2)
        self.assertEqual((self.tasks(), self.select().total), (("M03",), None))

    def test_latest_or_no_scope(self):
        absent = read_plan_activation_gaps(self.make_asset("B").pk).current
        self.assertEqual(absent.counts, (1, None, None))
        self.assertEqual(self.select(absent).scope, "no_draft")
        self.signal_draft()
        self.save(self.signal_choice, expected_number=2)
        self.version = AssetPlanVersion.objects.get(number=3)
        latest_ids = tuple(self.version.items.order_by("position").values_list("pk", flat=True))
        self.applicable(*latest_ids)
        self.maintain(C(latest_ids[0], "save", {"rule": "condition"}))
        first = self.select().items[0]
        self.assertEqual((self.select().scope, first.key, set(first.missing)),
                         ("known", None, {"signal", "source", "condition", "reset"}))
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.submit(2)
        self.assertEqual(self.select().scope, "known")
        self.resolve(2, passed=False)
        self.assertEqual(self.select().scope, "known")
        self.save(self.signal_choice, expected_number=3)
        PlanItem._writer.filter(version__number=4).delete()
        self.assertEqual((self.select().scope, self.tasks()), ("unknown", ()))

    def test_replacement(self):
        self.signal_draft()
        self.replace_template()
        self.assertTrue(self.current().reference)
        self.assertEqual((self.select().scope, self.tasks()), ("reselect", ()))

    def test_partial_trust(self):
        self.signal_draft()
        for counter, expected in ((TriggerCounter, ("O01", "O02")), (InspectionCounter, ("M02", "M03"))):
            with self.subTest(counter=counter):
                counter._writer.update(number=3)
                self.assertEqual((self.tasks(), self.select().scope, self.select().total), (expected, "partial", None))
                counter._writer.update(number=1)
        self.review(Judgment(self.m02, "excluded", "无"), Judgment(self.m03, "excluded", "无"),
                    expected_number=1, draft_number=2)
        self.exempt(expected_review_number=2)
        ExemptionCounter._writer.update(number=2)
        self.assertEqual((self.tasks(), self.select().total), (("O01", "O02"), 2))
        ApplicabilityItem._writer.filter(plan_item_id=self.o01).update(note="")
        self.assertEqual((self.tasks(), self.select().scope), ((), "unknown"))

    def test_asset_and_reconfirmation(self):
        self.signal_draft()
        current = self.current()
        for code in (" ", 3, "A\x00"):
            asset = replace(current.header.asset, asset_code=code)
            selection = self.select(replace(current, header=replace(current.header, asset=asset)))
            self.assertEqual(selection.total, 4)
            self.assertTrue(all(not i.asset_valid and i.key is None for i in selection.items))
        original = self.select().items[0]
        self.applicable(self.m02, expected=1)
        stale = self.select().items[0]
        self.assertTrue(stale.reconfirm)
        self.assertEqual(stale.gap.values, original.gap.values)
