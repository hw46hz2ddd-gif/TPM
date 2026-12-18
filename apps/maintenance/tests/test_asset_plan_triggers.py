from dataclasses import FrozenInstanceError, replace
from io import BytesIO
from uuid import uuid4

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from openpyxl import load_workbook

from apps.maintenance import asset_plan_triggers as service
from apps.maintenance.asset_maintenance_exemption import read_exemption
from apps.maintenance.asset_plan_applicability import Judgment, save_applicability
from apps.maintenance.catalog_versions import register_catalog
from apps.maintenance.models import AssetPlanVersion, TemplateDecision
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.test_asset_plan_applicability import ApplicabilityFixture
from apps.maintenance.tests.test_catalog_comparison import workbook_bytes
from apps.workorders.models import WorkOrder


class TriggerFixture(ApplicabilityFixture):
    def catalog(self, *rows):
        data = workbook_bytes([(key, text, "Operator") for key, text in rows])
        book = load_workbook(BytesIO(data))
        book["Checklist - Other"].append(("M02", "检查", "Maintenance"))
        stream = BytesIO()
        book.save(stream)
        return register_catalog(stream.getvalue(), filename="test.xlsx", source_ref="static", actor=self.actor)

    def view(self, **kwargs):
        return service.read_triggers(self.asset.pk, **kwargs)

    def expanded(self):
        ids = [self.catalog_a.items.get(task_id=k).pk for k in ("M-1", "M02")]
        items = tuple(replace(self.draft.items[0], catalog_item_id=pk) for pk in ids)
        self.extra = self.publish(replace(self.draft, items=items), *ids)
        self.save(self.both, self.extra, expected_number=1)
        self.version = AssetPlanVersion.objects.get(number=2)
        self.m, self.o, self.month, self.other = self.version.items.order_by("position").values_list("pk", flat=True)

    def applicable(self, *ids, expected=0):
        return save_applicability(self.asset.pk, draft_number=self.version.number, expected_number=expected,
                                  actor=self.actor, reason="核实",
                                  changes=tuple(Judgment(pk, "applicable", "手册") for pk in ids))


class ReadTests(TriggerFixture, TestCase):
    def test_missing_draft(self):
        asset = self.make_asset("B")
        view = service.read_triggers(asset.pk)
        self.assertEqual((view.draft_number, view.review_number, view.number), (0, 0, 0))
        self.assertEqual(view.blockers, ("draft_required",))
        self.assert_error("asset_not_found", service.read_triggers, uuid4())
        self.assert_error("plan_not_found", service.read_triggers, asset.pk, draft_number=1)
        self.assert_error("trigger_not_found", self.view, number=1)

    def test_mixed_roles(self):
        self.expanded()
        self.assertIn("maintenance_pending", self.view().blockers)
        review = self.applicable(self.m, self.other)
        self.assertEqual(len(review.cadence_required), 1)
        with CaptureQueriesContext(connection) as sql:
            view = self.view()
        self.assertTrue(all(q["sql"].startswith("SELECT") for q in sql))
        weekly, monthly, other = view.items
        self.assertEqual(view.blockers, ())
        self.assertEqual(weekly.state, "empty")
        self.assertIn("first_due", weekly.missing)
        self.assertEqual(monthly.state, "pending")
        self.assertEqual(other.missing, ("rule",))
        self.assertEqual(view.operator[0].plan_item_id, self.o)
        with self.assertRaises(FrozenInstanceError):
            weekly.state = "filled"
        self.assertFalse(read_exemption(self.asset.pk).can_record)
        self.assertFalse(WorkOrder.objects.exists())

    def test_operator_only(self):
        self.save(replace(self.choice, item_ids=(self.daily,)), expected_number=1)
        view = self.view()
        self.assertEqual((view.blockers, view.items), (("operator_only",), ()))
        self.assertEqual(len(view.operator), 1)
        self.assertTrue(read_exemption(self.asset.pk).can_record)
        self.assertIn("old_draft", self.view(draft_number=1).blockers)

    def test_excluded(self):
        self.review(Judgment(self.m, "excluded", "无部件"))
        view = self.view()
        self.assertEqual(view.blockers, ("all_excluded",))
        self.assertEqual((view.items[0].item.note, view.items[0].missing), ("无部件", ()))
        self.assertTrue(read_exemption(self.asset.pk).can_record)

    def test_template_replaced(self):
        self.applicable(self.m)
        for n, passed in ((2, False), (3, True)):
            copy_template_draft(self.key, number=n - 1, actor=self.actor, reason="换版")
            self.submit(n)
            self.assertFalse(self.view().blockers)
            self.resolve(n, passed=passed)
        self.assertEqual(self.view().blockers, ("template_replaced",))
        TemplateDecision._writer.all().update(reference="")
        self.assert_error("plan_inconsistent", self.view)
