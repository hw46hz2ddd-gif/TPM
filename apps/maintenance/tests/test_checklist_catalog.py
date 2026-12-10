import io
import zipfile

from django.test import TestCase
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.worksheet.formula import ArrayFormula

from apps.assets.models import Asset, AssetImportBatch, AssetImportIssue
from apps.common.workbooks import WorkbookReadError
from apps.maintenance.checklist_catalog import (
    ChecklistCadence,
    ChecklistResponsible,
    preflight_checklist_catalog,
)


HEADERS = ("Task ID", "Task Description\nCN", "Responsible")
TEMPLATE = ('="Template"', '="模板"', '="Operator"')


def preflight_rows(overrides):
    workbook = Workbook(write_only=True)
    for cadence in ("Other", "Monthly", "Weekly", "Daily"):
        rows = overrides.get(cadence, [HEADERS, (cadence, "检查设备", "Operator")])
        if rows is not None:
            sheet = workbook.create_sheet(f"Checklist - {cadence}")
            for row in rows:
                sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return preflight_checklist_catalog(buffer, filename="catalog.xlsx")


def checklist_workbook_bytes():
    workbook = Workbook(write_only=True)
    instructions = workbook.create_sheet("Instructions")
    instructions.append(("Task ID", "Task Description\nCN", "Responsible"))
    instructions.append(("Excluded", "说明", "Operator"))
    for sheet_name, header_row, task_id, description, responsible in (
        ("Checklist - Other", 25, "Ot-1", "检查护罩", " MAINTENANCE "),
        ("Checklist - Monthly", 10, "M-1", "检查紧固件", "Maintenance"),
        ("Checklist - Weekly", 7, "W-1", "检查传感器", " oPeRaToR "),
        ("Checklist - Daily", 3, "D-1", "清洁设备", "Operator"),
    ):
        sheet = workbook.create_sheet(sheet_name)
        sheet.append((None, "Checklist instructions"))
        for _ in range(2, header_row):
            sheet.append(())
        sheet.append((None, " Responsible ", None, "Task ID", "Task Description\nCN"))
        sheet.append((None, '="Operator"', None, '="Template"', '="模板"'))
        sheet.append((None, responsible, None, f" {task_id} ", f" {description} "))
        sheet.append(("End of checklist",))
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


class ChecklistCatalogPreflightTests(TestCase):
    def test_chart_sheet_does_not_satisfy_required_catalog_worksheet(self):
        workbook = Workbook(write_only=True)
        for cadence in ("Weekly", "Monthly", "Other"):
            sheet = workbook.create_sheet(f"Checklist - {cadence}")
            sheet.append((*HEADERS, "Chart data"))
            sheet.append((cadence, "检查设备", "Operator", 1))
        chart_sheet = workbook.create_chartsheet("Checklist - Daily")
        chart = BarChart()
        chart.add_data(Reference(workbook["Checklist - Weekly"], min_col=4, min_row=2, max_row=2))
        chart_sheet.add_chart(chart)
        stream = io.BytesIO()
        workbook.save(stream)

        result = preflight_checklist_catalog(stream, filename="chart-sheet.xlsx")

        self.assertFalse(result.is_valid)
        self.assertEqual(result.missing_sheet_names, ("Checklist - Daily",))
        self.assertEqual(result.discovered_sheet_names,
                         ("Checklist - Weekly", "Checklist - Monthly", "Checklist - Other"))
        self.assertEqual([item.task_id for item in result.items], ["Weekly", "Monthly", "Other"])
        self.assertEqual(result.candidates, result.items)
        self.assertEqual([(issue.sheet_name, issue.row_number, issue.field_name, issue.reason)
                          for issue in result.issues],
                         [("Checklist - Daily", None, "sheet", "缺少工作表。")])

    def test_unreadable_catalog_worksheet_raises_workbook_read_error(self):
        # A truncated closing tag can surface only when read-only worksheet rows are consumed.
        damaged = io.BytesIO()
        with (zipfile.ZipFile(io.BytesIO(checklist_workbook_bytes())) as source,
              zipfile.ZipFile(damaged, "w") as target):
            for part in source.namelist():
                content = source.read(part)
                if part == "xl/worksheets/sheet2.xml":  # Checklist - Other
                    content = content.removesuffix(b"</worksheet>")
                target.writestr(part, content)
        with self.assertRaises(WorkbookReadError) as raised:
            preflight_checklist_catalog(damaged, filename="truncated-sheet.xlsx")
        self.assertEqual(raised.exception.original_value, "truncated-sheet.xlsx")
        self.assertIn("无法读取工作簿", raised.exception.reason)

    def test_keeps_duplicate_candidates_out_of_consumable_items_without_database_writes(self):
        def counts():
            return (Asset.objects.count(), AssetImportBatch.objects.count(), AssetImportIssue.objects.count())

        self.assertEqual(counts(), (0, 0, 0))
        with self.assertNumQueries(0):
            result = preflight_rows({
                "Daily": [
                    HEADERS, (" Local ", "检查一", "Operator"), ("Straße", "检查二", "Maintenance"),
                    ("local", "检查三", "Operator"), ("OK", None, "Maintenance"),
                    ("D-5", "保留", "Maintenance"),
                ],
                "Monthly": [HEADERS, (" STRASSE ", "检查四", "Operator")],
            })
        self.assertEqual(counts(), (0, 0, 0))
        self.assertFalse(result.is_valid)
        self.assertEqual([item.task_id for item in result.candidates],
                         ["Local", "Straße", "local", "D-5", "Weekly", "STRASSE", "Other"])
        self.assertEqual([item.task_id for item in result.items], ["D-5", "Weekly", "Other"])
        self.assertEqual(result.cadence_counts, {"daily": 1, "weekly": 1, "monthly": 0, "other": 1})
        self.assertEqual((result.operator_count, result.maintenance_count), (2, 1))
        expected = [
            ("Checklist - Daily", 2, "Task ID", " Local ", "重复"),
            ("Checklist - Daily", 3, "Task ID", "Straße", "重复"),
            ("Checklist - Daily", 4, "Task ID", "local", "重复"),
            ("Checklist - Daily", 5, "Task Description\nCN", "", "为空"),
            ("Checklist - Monthly", 2, "Task ID", " STRASSE ", "重复"),
        ]
        self.assertEqual(
            [(i.sheet_name, i.row_number, i.field_name, i.original_value) for i in result.issues],
            [fields[:4] for fields in expected],
        )
        for issue, (*_, category) in zip(result.issues, expected, strict=True):
            self.assertIn(category, issue.reason)

    def test_reports_invalid_static_rows_and_non_template_formulas(self):
        result = preflight_rows({"Daily": [
            HEADERS,
            ("D-2", '="mixed"', "Operator"),
            (None, " ", "Operator"),
            ("D-4", "检查", None),
            (False, True, False),
            (123, 456, 789),
            ("D-7", "检查", "Supervisor"),
            (ArrayFormula("A8", '="D"'), '="检查"', '="Maintenance"'),
            ("D-9", "'=SUM(A1:A2)", " oPeRaToR "),
            (None, None, None, "日历"),
        ]})
        self.assertFalse(result.is_valid)
        self.assertEqual(result.candidates, result.items)
        self.assertEqual([item.task_id for item in result.items],
                         ["D-9", "Weekly", "Monthly", "Other"])
        self.assertEqual(result.items[0].description_cn, "'=SUM(A1:A2)")
        self.assertEqual(result.items[0].responsible, ChecklistResponsible.OPERATOR)
        expected = [
            (2, "Task Description\nCN", '="mixed"', "公式"),
            (3, "Task ID", "", "为空"),
            (3, "Task Description\nCN", " ", "为空"),
            (4, "Responsible", "", "为空"),
            (5, "Task ID", "False", "静态文本"),
            (5, "Task Description\nCN", "True", "静态文本"),
            (5, "Responsible", "False", "静态文本"),
            (6, "Task ID", "123", "静态文本"),
            (6, "Task Description\nCN", "456", "静态文本"),
            (6, "Responsible", "789", "静态文本"),
            (7, "Responsible", "Supervisor", "未知责任类型"),
            (8, "Task ID", '="D"', "公式"),
            (8, "Task Description\nCN", '="检查"', "公式"),
            (8, "Responsible", '="Maintenance"', "公式"),
        ]
        self.assertEqual(
            [(i.sheet_name, i.row_number, i.field_name, i.original_value) for i in result.issues],
            [("Checklist - Daily", row, field, value) for row, field, value, _ in expected],
        )
        for issue, (_, _, _, category) in zip(result.issues, expected, strict=True):
            self.assertIn(category, issue.reason)

    def test_reports_missing_sheets_and_invalid_catalog_headers(self):
        catalog_issue = (None, "catalog", "没有静态目录项")
        cases = [
            ("missing", None, [(None, "sheet", "缺少工作表")]),
            ("too late", [()] * 25 + [HEADERS],
             [catalog_issue, (None, "header", "未找到目录表头")]),
            ("partial", [(), HEADERS[:2]],
             [catalog_issue, (2, "Responsible", "缺少表头")]),
            ("repeated column", [(), (*HEADERS, "Task ID")],
             [catalog_issue, (2, "Task ID", "表头重复")]),
            ("repeated row", [HEADERS, (), HEADERS],
             [catalog_issue, (3, "header", "表头重复")]),
            ("template only", [HEADERS, TEMPLATE], [catalog_issue]),
        ]
        for name, rows, expected in cases:
            with self.subTest(name=name):
                result = preflight_rows({"Daily": rows})
                self.assertEqual([item.task_id for item in result.candidates],
                                 ["Weekly", "Monthly", "Other"])
                self.assertEqual(result.candidates, result.items)
                self.assertFalse(result.is_valid)
                self.assertEqual(result.missing_sheet_names,
                                 ("Checklist - Daily",) if rows is None else ())
                self.assertEqual(
                    [(i.sheet_name, i.row_number, i.field_name) for i in result.issues],
                    [("Checklist - Daily", row, field) for row, field, _ in expected],
                )
                for issue, (_, _, category) in zip(result.issues, expected, strict=True):
                    self.assertIn(category, issue.reason)

    def test_parses_valid_catalog_and_skips_adjacent_formula_templates(self):
        result = preflight_checklist_catalog(
            io.BytesIO(checklist_workbook_bytes()), filename="catalog.xlsx"
        )

        self.assertTrue(result.is_valid)
        self.assertEqual(len(result.candidates), 4)
        self.assertEqual(result.candidates, result.items)
        self.assertEqual(result.candidate_count, 4)
        self.assertEqual(result.item_count, 4)
        self.assertEqual(
            [item.cadence for item in result.items],
            [
                ChecklistCadence.DAILY,
                ChecklistCadence.WEEKLY,
                ChecklistCadence.MONTHLY,
                ChecklistCadence.OTHER,
            ],
        )
        self.assertEqual(result.cadence_counts, {"daily": 1, "weekly": 1, "monthly": 1, "other": 1})
        self.assertEqual(result.operator_count, 2)
        self.assertEqual(result.maintenance_count, 2)
        self.assertEqual(result.issues, ())
        self.assertEqual(result.missing_sheet_names, ())
        self.assertEqual(
            result.discovered_sheet_names,
            ("Checklist - Daily", "Checklist - Weekly", "Checklist - Monthly", "Checklist - Other"),
        )
        self.assertEqual(
            [
                (item.sheet_name, item.source_row_number, item.task_id, item.description_cn, item.responsible)
                for item in result.items
            ],
            [
                ("Checklist - Daily", 5, "D-1", "清洁设备", ChecklistResponsible.OPERATOR),
                ("Checklist - Weekly", 9, "W-1", "检查传感器", ChecklistResponsible.OPERATOR),
                ("Checklist - Monthly", 12, "M-1", "检查紧固件", ChecklistResponsible.MAINTENANCE),
                ("Checklist - Other", 27, "Ot-1", "检查护罩", ChecklistResponsible.MAINTENANCE),
            ],
        )
