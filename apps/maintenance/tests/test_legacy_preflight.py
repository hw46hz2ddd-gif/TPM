from dataclasses import FrozenInstanceError, replace
from unittest.mock import patch
from uuid import uuid4

from django.db import DatabaseError, connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.maintenance import asset_plan_readiness
from apps.maintenance.legacy_preflight import LegacyPlanReport, LegacyPlanRow, preflight_legacy_plans
from apps.maintenance.tests import test_asset_plan_selection as selection
from apps.maintenance.tests.test_legacy_drafts import LegacyFixture, OPERATOR
from apps.maintenance.tests.test_legacy_rows import ROW
from apps.maintenance.tests.test_trigger_rules import TIME


FULL = replace(ROW, parameters=dict(TIME, rule="calendar"))


class ReportTests(LegacyFixture, TestCase):
    def report(self, *raw, key=None):
        key = key or self.catalog_a.pk
        result = preflight_legacy_plans(catalog_id=key, rows=raw)
        self.assertIsInstance(result, LegacyPlanReport)
        return result

    def test_public_row(self):
        self.assertEqual(self.report(LegacyPlanRow()).unassigned[0].row.position, 1)

    def filled(self):
        self.applicable(self.m)
        self.configure(self.m)

    def test_partition(self):
        self.filled()
        self.make_asset("B")
        rows = (FULL, replace(ROW, asset_code="B"), replace(ROW, description_cn="读数"),
                replace(ROW, former_code=True), FULL)
        with patch.object(asset_plan_readiness, "_read_once", wraps=asset_plan_readiness._read_once) as read:
            report = self.report(*(replace(r, row_number=i) for i, r in enumerate(rows, 1)))
        self.assertEqual(read.call_count, 2)
        self.assertEqual([[x.row.position for x in g.rows] for g in report.groups], [[1, 3, 5], [2]])
        a, b = report.groups
        self.assertEqual((a.header.draft_number, a.header.config_number, b.header.draft_number), (1, 1, 0))
        self.assertEqual(b.rows[0].draft.state, "尚未建稿")
        self.assertEqual(report.unassigned[0].row.position, 4)
        self.assertIsNone(report.unassigned[0].draft)
        self.assertEqual(a.rows[0].related, (1, 3, 5))
        self.assertIsNone(a.rows[1].draft)
        self.assertFalse(a.rows[1].task.candidates)
        self.assertEqual(report.external, ((self.asset.pk, self.m, "calendar"),))
        self.assertEqual((sum(dict(report.counts.outcomes).values()), report.counts.total), (5, 5))
        self.assertEqual(report.counts.duplicate_groups, 1)
        self.assertEqual(dict(report.counts.risks)["duplicate_task"], 3)

    def test_one_of_each(self):
        self.filled()
        report = self.report(FULL, replace(ROW, row_number=3, asset_id=uuid4()),
                             replace(ROW, row_number=4, asset_code="X"), replace(OPERATOR, row_number=5))
        labels = ("来源无法核实", "需人工核对", "仍需补录", "本次可比字段一致")
        self.assertEqual([dict(report.counts.outcomes)[k] for k in labels], [1, 1, 1, 1])
        line = report.groups[0].rows[0]
        self.assertEqual(line.outcome, labels[-1])
        self.assertIn("current_code_only", [i.code for i in line.issues])
        self.assertTrue(report.external)
        self.assertIn("不", report.scope)

    def test_missing_and_changed(self):
        self.filled()
        raw = replace(ROW, cadence="other", parameters={"rule": "calendar", "frequency": "quarterly"})
        line, = self.report(raw).groups[0].rows
        self.assertEqual((line.outcome, line.draft.differences[0].after), ("需人工核对", "weekly"))
        self.assertIn("first_due", line.old.missing)
        self.assertIn("cadence_changed", [i.code for i in line.issues])
        self.assertFalse(line.draft.missing)
        self.assertEqual(self.report(replace(FULL, sheet=None)).groups[0].rows[0].outcome, "仍需补录")

    def test_invalid_row_isolated(self):
        self.filled()
        invalid = replace(OPERATOR, row_number=3, parameters={"rule": "dual"})
        report = self.report(invalid, FULL)
        self.assertEqual([line.outcome for line in report.groups[0].rows], ["仍需补录", "本次可比字段一致"])
        self.assertEqual(dict(report.counts.risks)["invalid_parameter"], 1)

    def test_bad_catalog_keeps_duplicates(self):
        report = self.report(FULL, FULL, key=uuid4())
        self.assertEqual((report.catalog_problem.code, report.counts.duplicate_groups), ("catalog_not_found", 1))
        self.assertIsNone(report.groups[0].header)
        self.assertEqual(dict(report.counts.outcomes)["来源无法核实"], 2)

    def test_all_candidates(self):
        with patch.object(asset_plan_readiness, "_read_once", side_effect=AssertionError):
            group, = self.report(replace(ROW, task_id=None)).groups
        self.assertIsNone(group.header)
        self.assertIsNone(group.rows[0].draft)
        self.assertEqual(group.rows[0].task.candidates[0].item.task_id, "Straße")

    def test_empty_configuration(self):
        self.applicable(self.m)
        line, = self.report(FULL).groups[0].rows
        self.assertEqual((line.outcome, line.draft.config_state), ("仍需补录", "empty"))
        self.assertIn("first_due", line.draft.missing)

    def test_read_only(self):
        self.filled()
        snapshot = selection.SelectionQueryTests.business_rows
        before = snapshot()
        counts = []
        data = dict(TIME, rule="calendar")
        for n in (1, 40):
            rows = tuple(replace(ROW, row_number=i+1, parameters=data) for i in range(n))
            with (CaptureQueriesContext(connection) as queries,
                  patch("openpyxl.load_workbook", side_effect=AssertionError),
                  patch("socket.create_connection", side_effect=AssertionError)):
                report = self.report(*rows)
            counts.append(len(queries))
            for query in queries:
                sql = query["sql"].strip().upper()
                self.assertTrue(sql.startswith("SELECT "), sql)
                self.assertNotRegex(sql, r"FOR (NO KEY )?UPDATE|FOR (KEY )?SHARE")
        self.assertEqual(counts[0], counts[1])
        self.assertEqual(before, snapshot())
        data.clear()
        with self.assertNumQueries(0):
            self.assertIn("手册", repr(report))
            self.assertEqual(dict(report.groups[0].rows[0].row.values)["basis"], "手册")
            with self.assertRaises(FrozenInstanceError):
                report.groups = ()

    def test_unknown_error(self):
        for error in (DatabaseError, RuntimeError):
            with patch.object(asset_plan_readiness, "_read_once", side_effect=error):
                with self.assertRaises(error):
                    self.report(ROW)

    def test_late_uuid_conflict_revokes_current_code_only_rows(self):
        other = self.make_asset("B")
        self.filled()
        with patch.object(asset_plan_readiness, "_read_once", wraps=asset_plan_readiness._read_once) as read:
            report = self.report(FULL, FULL, replace(FULL, asset_id=other.pk))
        self.assertEqual([line.row.position for line in report.unassigned], [1, 2, 3])
        self.assertFalse(report.groups or report.external or report.duplicates)
        self.assertEqual(read.call_count, 0)
        for line in report.unassigned:
            self.assertIsNone(line.draft)
            self.assertIn("source_conflict", [issue.code for issue in line.issues])
