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
    def test_skips_adjacent_array_template_with_only_its_anchor_stored(self):
        result = preflight_rows({"Daily": [
            HEADERS,
            (ArrayFormula("A2:C2", '="模板"'),),
            ("D-1", "检查护罩", "Maintenance"),
        ]})

        self.assertEqual([(i.row_number, i.field_name, i.reason) for i in result.issues], [])
        self.assertTrue(result.is_valid)
        self.assertEqual(result.candidates, result.items)
        self.assertEqual([item.task_id for item in result.items], ["D-1", "Weekly", "Monthly", "Other"])
        self.assertEqual(result.items[0].source_row_number, 3)

    def test_rejects_cached_members_through_the_end_of_an_array_formula(self):
        result = preflight_rows({"Daily": [
            HEADERS,
            (ArrayFormula("A2:A4", '="id"'), ArrayFormula("B2:B3", '="描述"'),
             ArrayFormula("C2:C3", '="Operator"')),
            ("cached-id", "缓存描述", "Operator"),
            ("cached-id-2", "静态描述", "Maintenance"),
            ("static-id", "静态描述", "Maintenance"),
        ]})

        self.assertEqual([item.task_id for item in result.candidates],
                         ["static-id", "Weekly", "Monthly", "Other"])
        self.assertEqual(result.items, result.candidates)
        self.assertFalse(result.is_valid)
        self.assertEqual([(i.row_number, i.field_name, i.reason) for i in result.issues], [
            (3, "Task ID", "目录字段不能使用公式。"),
            (3, "Task Description\nCN", "目录字段不能使用公式。"),
            (3, "Responsible", "目录字段不能使用公式。"),
            (4, "Task ID", "目录字段不能使用公式。"),
        ])

    def test_formula_range_does_not_create_catalog_rows_after_stored_data(self):
        result = preflight_rows({"Daily": [
            HEADERS,
            (ArrayFormula("A2:A3", '="D"'), ArrayFormula("B2:B3", '="描述"'),
             ArrayFormula("C2:C3", '="Operator"')),
        ]})

        self.assertFalse(result.is_valid)
        self.assertEqual(len(result.issues), 1)
        issue, = result.issues
        self.assertEqual((issue.sheet_name, issue.row_number, issue.field_name, issue.reason),
                         ("Checklist - Daily", None, "catalog", "检查表没有静态目录项。"))

    def test_formula_range_skips_absent_and_calendar_only_rows_before_cached_values(self):
        workbook = Workbook()
        daily = workbook.active
        daily.title = "Checklist - Daily"
        daily.append(HEADERS)
        daily.append((ArrayFormula("A2:A5", '="D"'), ArrayFormula("B2:B5", '="描述"'),
                      ArrayFormula("C2:C5", '="Operator"')))
        daily["D4"] = "日历"
        daily["A5"], daily["B5"], daily["C5"] = "D", "显示值", "Operator"
        for cadence in ("Weekly", "Monthly", "Other"):
            sheet = workbook.create_sheet(f"Checklist - {cadence}")
            sheet.append(HEADERS)
            sheet.append((cadence, "检查", "Maintenance"))
        stream = io.BytesIO()
        workbook.save(stream)

        result = preflight_checklist_catalog(stream, filename="sparse-catalog.xlsx")

        self.assertFalse(result.is_valid)
        self.assertEqual([item.task_id for item in result.items], ["Weekly", "Monthly", "Other"])
        self.assertEqual([(i.row_number, i.field_name, i.reason) for i in result.issues], [
            (None, "catalog", "检查表没有静态目录项。"),
            (5, "Task ID", "目录字段不能使用公式。"),
            (5, "Task Description\nCN", "目录字段不能使用公式。"),
            (5, "Responsible", "目录字段不能使用公式。"),
        ])

    def test_understated_dimensions_do_not_hide_a_trailing_duplicate(self):
        workbook = Workbook()
        daily = workbook.active
        daily.title = "Checklist - Daily"
        daily.append(HEADERS)
        daily.append(("D-1", "早", "Operator"))
        daily["A30"], daily["B30"], daily["C30"] = "d-1", "晚", "Maintenance"
        for cadence in ("Weekly", "Monthly", "Other"):
            sheet = workbook.create_sheet(f"Checklist - {cadence}")
            sheet.append(HEADERS)
            sheet.append((cadence, "检查", "Operator"))
        original, understated = io.BytesIO(), io.BytesIO()
        workbook.save(original)
        with zipfile.ZipFile(original) as source, zipfile.ZipFile(understated, "w") as target:
            for name in source.namelist():
                part = source.read(name)
                if name == "xl/worksheets/sheet1.xml":
                    part = part.replace(b'<dimension ref="A1:C30"', b'<dimension ref="A1:C2"')
                target.writestr(name, part)

        result = preflight_checklist_catalog(understated, filename="dimensions.xlsx")

        self.assertEqual([i.task_id for i in result.candidates], ["D-1", "d-1", "Weekly", "Monthly", "Other"])
        self.assertEqual([i.task_id for i in result.items], ["Weekly", "Monthly", "Other"])
        self.assertEqual([(i.row_number, i.reason) for i in result.issues],
                         [(2, "Task ID 重复。"), (30, "Task ID 重复。")])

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
