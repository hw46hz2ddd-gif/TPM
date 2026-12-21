from dataclasses import FrozenInstanceError, replace
from io import BytesIO
from uuid import uuid4

from django.db import DatabaseError, connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from openpyxl import load_workbook

from apps.maintenance.asset_plan_inspections import TriggerChange as C, inspection_history, read_inspections
from apps.maintenance.asset_plan_triggers import save_triggers
from apps.maintenance.catalog_versions import register_catalog
from apps.maintenance.models import InspectionCounter, InspectionEntry
from apps.maintenance.tests.inspection_fixtures import InspectionFixture
from apps.maintenance.tests.test_catalog_comparison import workbook_bytes
from apps.maintenance.tests.test_trigger_rules import TIME


class InspectionReadTests(InspectionFixture, TestCase):
    def view_inspections(self, **kwargs):
        return read_inspections(self.asset.pk, **kwargs)

    def fill(self):
        self.applicable(self.o)
        return self.inspect_save(C(self.o, "save", TIME))

    def test_missing_asset(self):
        self.assert_error("asset_not_found", read_inspections, uuid4())
        self.assert_error("plan_not_found", self.view_inspections, draft_number=2)
        for number in (True, 0, -1, "1", 1, 1.5):
            self.assert_error("inspection_not_found", self.view_inspections, number=number)

    def test_no_plan(self):
        asset = self.make_asset("empty")
        view = read_inspections(asset.pk)
        self.assertEqual((view.draft, view.blockers), (None, ("draft_required",)))
        self.assert_error("inspection_not_found", read_inspections, asset.pk, number=1)

    def test_historical(self):
        self.add_other()
        self.applicable(self.o, self.other_o)
        first = self.inspect_save(C(self.o, "save", TIME), C(self.other_o, "save", {"rule": "calendar"}))
        self.assertEqual(first, self.view_inspections())
        self.inspect_save(C(self.o, "save", dict(TIME, basis="更正")), number=1, actor=self.actor)
        self.applicable(self.o, expected=1)
        self.inspect_save(C(self.o, "clear", {}), number=2, review=2)
        past = self.view_inspections(number=1)
        self.assertEqual((past.number, past.review_number, past.items[0].state), (1, 1, "filled"))
        self.assertIn("historical", past.blockers)
        self.assertEqual(self.view_inspections(number=2).items[1], past.items[1])
        self.assertEqual(self.view_inspections(number=3).items[0].state, "empty")
        with self.assertRaises(FrozenInstanceError):
            past.items[0].state = "empty"
        history = inspection_history(self.asset.pk)
        self.assertEqual(tuple(b.number for b in history.batches), (3, 2, 1))
        last, middle, first = history.batches
        self.assertEqual((first.actor_id, middle.actor_id, first.change_reason), (self.peer.pk, self.actor.pk, "核对"))
        self.assertEqual(first.changes[0].origin.actor_id, self.actor.pk)
        self.assertEqual(dict(middle.changes[0].before)["basis"], "手册")
        self.assertEqual(dict(last.changes[0].before)["basis"], "更正")
        self.assertFalse(last.changes[0].values)

    def test_skip_gap_forbidden(self):
        self.fill()
        self.save(self.choice, expected_number=1)
        self.save(self.both, expected_number=2)
        view = self.view_inspections()
        self.assertEqual((view.previous.draft_number, view.previous.matches), (2, ()))

    def test_new_draft(self):
        self.fill()
        self.asset.asset_code = "B"
        self.asset.save()
        self.add_other()
        view = self.view_inspections()
        row = view.items[0]
        self.assertEqual((view.number, view.review_number, row.state), (0, 0, "pending"))
        self.assertFalse(row.values)
        self.assertEqual(view.asset.asset_code, "B")
        prior, = view.previous.matches
        self.assertEqual((prior.plan_item_id, prior.row.state), (self.o, "filled"))
        self.assertIn("old_draft", self.view_inspections(draft_number=1).blockers)
        self.applicable(self.o)
        self.assertEqual(self.view_inspections().items[0].state, "empty")

    def test_cleared_before_new_selection(self):
        self.fill()
        self.inspect_save(C(self.o, "clear", {}), number=1)
        self.save(self.both, expected_number=1)
        row = self.view_inspections().previous.matches[0].row
        self.assertEqual((row.last.action, row.last.before, row.last.values), ("clear", (), ()))

    def test_role_change(self):
        self.applicable(self.m)
        save_triggers(self.asset.pk, draft_number=1, expected_review_number=1, expected_number=0,
                      actor=self.actor, change_reason="维护", changes=(C(self.m, "save", TIME),))
        data = workbook_bytes([("001", "读数", "Operator")])

        book = load_workbook(BytesIO(data))
        book["Checklist - Weekly"]["C2"] = "Operator"
        stream = BytesIO()
        book.save(stream)
        catalog = register_catalog(stream.getvalue(), filename="rev.xlsx", source_ref="rev", actor=self.actor)
        self.approve(catalog)
        draft = self.content(catalog)
        choice = self.publish(replace(draft, items=draft.items[:1]), draft.items[0].catalog_item_id)
        self.save(choice, catalog_id=catalog.pk, expected_number=1)
        match, = self.view_inspections().previous.matches
        self.assertIn("responsibility", match.changes)
        self.assertEqual((match.row.values, match.row.last, match.row.item.note), ((), None, ""))

    def test_unavailable(self):
        self.fill()
        InspectionCounter._writer.update(number=2)
        self.save(self.both, expected_number=1)
        self.assertEqual(self.view_inspections().previous.state, "unavailable")

    def test_late_damage_does_not_hide_valid_prefix(self):
        self.fill()
        InspectionCounter._writer.update(number=2)
        self.assertEqual(self.view_inspections(number=1).items[0].state, "filled")
        self.assertIsNone(self.view_inspections().number)

    def test_damaged_selected_batch(self):
        self.fill()
        InspectionEntry._writer.update(parameters={"rule": "runtime"})
        self.assert_error("inspection_inconsistent", self.view_inspections, number=1)

    def test_comparison_does_not_swallow_database_errors(self):
        self.fill()
        self.save(self.both, expected_number=1)

        def fail(execute, sql, params, many, context):
            if "maintenance_inspectioncounter" in sql and self.version.pk in (params or ()):
                raise DatabaseError("unavailable")
            return execute(sql, params, many, context)

        with connection.execute_wrapper(fail), self.assertRaises(DatabaseError):
            self.view_inspections()

    def test_read_only(self):
        self.fill()
        with CaptureQueriesContext(connection) as sql:
            self.view_inspections()
            inspection_history(self.asset.pk)
        self.assertTrue(all(q["sql"].startswith("SELECT") for q in sql))
