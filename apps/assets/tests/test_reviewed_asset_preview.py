import io
from dataclasses import replace

from django.test import TestCase
from openpyxl import load_workbook
from openpyxl.worksheet.formula import ArrayFormula

from apps.assets.models import Asset, AssetImportBatch, AssetImportIssue
from apps.assets.services.reviewed_asset_preflight import (
    ReviewedAssetIssue,
    preflight_reviewed_asset_workbook,
)
from apps.assets.services.reviewed_asset_preview import build_reviewed_asset_import_preview
from apps.assets.services.imports import InvalidWorkbook
from apps.assets.services.source_remediation import CONFIRMATION_SHEET
from apps.assets.tests.test_reviewed_asset_preflight import (
    approved_copy,
    default_approval_rows,
    edit_workbook,
    remediation_workbook_bytes,
    reviewed_copy,
)


IMPORT_HEADERS = (
    "设备编号",
    "设备名称",
    "型号",
    "位置",
    "投用年份",
    "设备责任人",
    "所属产线",
    "所属工序",
    "制造商",
)
FULL_APPROVAL_HEADERS = (
    "规范化 ID",
    "源行号",
    "是否重复",
    "批准_Asset ID",
    "批准_父资产 ID",
    "批准_设备名称",
    "批准_型号",
    "批准_制造商",
    "批准_序列号",
    "批准_投用日期",
    "规范化投用年份",
    "批准_关键度",
    "批准_个人责任人",
    "批准_位置",
    "批准_描述",
    "批准_型号标记",
    "批准_生产线",
    "批准_工序",
    "审核备注",
)


def approved_result(rows=None):
    pristine = remediation_workbook_bytes()
    reviewed = approved_copy(pristine, rows)
    return preflight_reviewed_asset_workbook(
        io.BytesIO(pristine),
        io.BytesIO(reviewed),
        pristine_filename="pristine.xlsx",
        reviewed_filename="reviewed.xlsx",
    )


def blocked_result():
    pristine = remediation_workbook_bytes()
    return preflight_reviewed_asset_workbook(
        io.BytesIO(pristine),
        io.BytesIO(reviewed_copy(pristine)),
        pristine_filename="pristine.xlsx",
        reviewed_filename="reviewed.xlsx",
    )


def workbook_records(sheet):
    headers = tuple(cell.value for cell in sheet[1])
    return headers, [dict(zip(headers, row)) for row in sheet.iter_rows(min_row=2, values_only=True)]


class ReviewedAssetPreviewTests(TestCase):
    def test_successful_preview_contains_four_exact_sheets_and_preserves_all_approvals(self):
        result = approved_result()
        before = (
            Asset.objects.count(),
            AssetImportBatch.objects.count(),
            AssetImportIssue.objects.count(),
        )

        with self.assertNumQueries(0):
            content = build_reviewed_asset_import_preview(result)

        workbook = load_workbook(io.BytesIO(content), data_only=False)
        self.addCleanup(workbook.close)
        self.assertEqual(workbook.sheetnames, ["导入预览", "完整批准资产", "预检摘要", "预检问题"])
        preview_headers, preview_rows = workbook_records(workbook["导入预览"])
        self.assertEqual(preview_headers, IMPORT_HEADERS)
        self.assertEqual(
            preview_rows,
            [
                dict(zip(IMPORT_HEADERS, result.approvals[0].import_values())),
                dict(zip(IMPORT_HEADERS, result.approvals[1].import_values())),
            ],
        )
        full_headers, full_rows = workbook_records(workbook["完整批准资产"])
        self.assertEqual(full_headers, FULL_APPROVAL_HEADERS)
        self.assertEqual(len(full_rows), 2)
        self.assertEqual(full_rows[0]["规范化 ID"], "a-1")
        self.assertEqual(full_rows[0]["源行号"], "3\n4")
        self.assertEqual(full_rows[0]["是否重复"], "是")
        self.assertEqual(full_rows[0]["批准_序列号"], "SER-A")
        self.assertEqual(full_rows[0]["批准_关键度"], "A")
        self.assertEqual(full_rows[0]["批准_描述"], "Primary pump")
        self.assertEqual(full_rows[0]["批准_型号标记"], "Mark A")
        self.assertEqual(full_rows[0]["审核备注"], "Resolved duplicate source rows.")
        self.assertEqual(full_rows[0]["规范化投用年份"], 2020)
        summary = dict(workbook["预检摘要"].iter_rows(values_only=True))
        self.assertEqual(summary["预检状态"], "可生成导入预览")
        self.assertEqual(summary["原始整改表 SHA-256"], result.pristine_sha256)
        self.assertEqual(summary["审核表 SHA-256"], result.reviewed_sha256)
        self.assertEqual(summary["批准资产数"], 2)
        self.assertEqual(summary["重复 ID 组"], 1)
        self.assertEqual((summary["关键度 A"], summary["关键度 B"], summary["关键度 C"]), (1, 1, 0))
        self.assertEqual(summary["数据库导入"], "未执行数据库导入")
        self.assertIn("受控导入", summary.get("导入限制", ""))
        self.assertIn("序列号", summary["导入限制"])
        issues = workbook["预检问题"]
        self.assertEqual(issues.max_row, 1)
        self.assertEqual(tuple(cell.value for cell in issues[1]), ("类型", "源行", "Asset ID", "字段", "原值", "原因"))
        self.assertEqual(workbook._external_links, [])
        self.assertFalse(
            any(
                cell.data_type == "f"
                for sheet in workbook
                for row in sheet.iter_rows()
                for cell in row
            )
        )
        for sheet_name in ("导入预览", "完整批准资产"):
            sheet = workbook[sheet_name]
            self.assertEqual(sheet.freeze_panes, "A2")
            self.assertEqual(sheet.auto_filter.ref, sheet.dimensions)
        self.assertEqual(
            (
                Asset.objects.count(),
                AssetImportBatch.objects.count(),
                AssetImportIssue.objects.count(),
            ),
            before,
        )

    def test_blocked_preview_has_header_only_import_sheet_and_bounded_issue_rows(self):
        result = blocked_result()

        workbook = load_workbook(io.BytesIO(build_reviewed_asset_import_preview(result)), data_only=False)
        self.addCleanup(workbook.close)

        preview = workbook["导入预览"]
        self.assertEqual(preview.max_row, 1)
        self.assertEqual(tuple(cell.value for cell in preview[1]), IMPORT_HEADERS)
        issues = workbook["预检问题"]
        self.assertEqual(issues.max_row, len(result.issues) + 1)
        issue_headers, issue_rows = workbook_records(issues)
        self.assertEqual(issue_headers, ("类型", "源行", "Asset ID", "字段", "原值", "原因"))
        self.assertEqual(len(issue_rows), len(result.issues))
        self.assertTrue(all(row["类型"] == "阻断问题" for row in issue_rows))
        self.assertEqual(dict(workbook["预检摘要"].iter_rows(values_only=True))["预检状态"], "阻止导入预览")

    def test_preview_preserves_formula_like_text_as_literal_without_formulas(self):
        result = approved_result()
        raw_values = list(result.approvals[1].raw_approval_values)
        raw_values[10] = "=not-a-formula"
        changed_approval = replace(
            result.approvals[1],
            description="=not-a-formula",
            raw_approval_values=tuple(raw_values),
        )
        changed_result = replace(result, approvals=(result.approvals[0], changed_approval))

        workbook = load_workbook(
            io.BytesIO(build_reviewed_asset_import_preview(changed_result)),
            data_only=False,
        )
        self.addCleanup(workbook.close)

        _, full_rows = workbook_records(workbook["完整批准资产"])
        self.assertEqual(full_rows[1]["批准_描述"], "'=not-a-formula")
        self.assertFalse(
            any(
                cell.data_type == "f"
                for sheet in workbook
                for row in sheet.iter_rows()
                for cell in row
            )
        )

    def test_preview_records_blank_parent_and_serial_exception_counts(self):
        rows = default_approval_rows()
        rows[1]["批准_序列号"] = ""
        rows[1]["审核备注"] = "Serial plate missing; accepted by equipment engineer."
        result = approved_result(rows)

        workbook = load_workbook(io.BytesIO(build_reviewed_asset_import_preview(result)))
        self.addCleanup(workbook.close)
        summary = dict(workbook["预检摘要"].iter_rows(values_only=True))

        self.assertEqual(summary["空父资产 ID"], 2)
        self.assertEqual(summary["空序列号例外"], 1)
        self.assertEqual(summary["接受例外数"], 1)
        _, full_rows = workbook_records(workbook["完整批准资产"])
        self.assertIsNone(full_rows[1]["批准_序列号"])
        self.assertIn("accepted", full_rows[1]["审核备注"])

    def test_preview_rejects_cell_text_over_excel_limit(self):
        result = approved_result()
        oversized_value = "=" + "A" * 32_766
        raw_values = list(result.approvals[1].raw_approval_values)
        raw_values[10] = oversized_value
        oversized = replace(
            result.approvals[1],
            description=oversized_value,
            raw_approval_values=tuple(raw_values),
        )
        changed_result = replace(result, approvals=(result.approvals[0], oversized))

        with self.assertRaisesRegex(InvalidWorkbook, "32,767"):
            build_reviewed_asset_import_preview(changed_result)

    def test_blocked_report_never_serializes_formula_objects_as_formulas(self):
        pristine = remediation_workbook_bytes()
        reviewed = approved_copy(pristine)

        def add_array_formula(workbook):
            sheet = workbook[CONFIRMATION_SHEET]
            columns = {cell.value: index for index, cell in enumerate(sheet[1], start=1)}
            cell = sheet.cell(2, columns["批准_投用日期"])
            cell.value = ArrayFormula(ref=cell.coordinate, text="=1+1")

        reviewed = edit_workbook(reviewed, add_array_formula)
        result = preflight_reviewed_asset_workbook(
            io.BytesIO(pristine),
            io.BytesIO(reviewed),
            pristine_filename="pristine.xlsx",
            reviewed_filename="reviewed.xlsx",
        )
        self.assertFalse(result.ready_for_import_preview)

        workbook = load_workbook(io.BytesIO(build_reviewed_asset_import_preview(result)), data_only=False)
        self.addCleanup(workbook.close)
        self.assertFalse(
            any(
                cell.data_type == "f"
                for sheet in workbook
                for row in sheet.iter_rows()
                for cell in row
            )
        )

    def test_full_approval_sheet_preserves_original_whitespace(self):
        rows = default_approval_rows()
        rows[1]["批准_描述"] = "  line one\nline two  "
        rows[1]["审核备注"] = "  keep this exact note  "
        result = approved_result(rows)

        workbook = load_workbook(io.BytesIO(build_reviewed_asset_import_preview(result)), data_only=False)
        self.addCleanup(workbook.close)
        _, full_rows = workbook_records(workbook["完整批准资产"])

        self.assertEqual(full_rows[1]["批准_描述"], "  line one\nline two  ")
        self.assertEqual(full_rows[1]["审核备注"], "  keep this exact note  ")

    def test_blocked_report_replaces_unserializable_oversized_cells_with_audit_marker(self):
        result = approved_result()
        oversized_value = "=" + "A" * 32_766
        raw_values = list(result.approvals[1].raw_approval_values)
        raw_values[10] = oversized_value
        oversized = replace(
            result.approvals[1],
            description=oversized_value,
            raw_approval_values=tuple(raw_values),
        )
        issue = ReviewedAssetIssue(3, "B-2", "批准_描述", oversized_value, "序列化后超过上限。")
        blocked = replace(result, approvals=(result.approvals[0], oversized), issues=(issue,))

        workbook = load_workbook(io.BytesIO(build_reviewed_asset_import_preview(blocked)), data_only=False)
        self.addCleanup(workbook.close)
        _, full_rows = workbook_records(workbook["完整批准资产"])
        self.assertIn("SHA-256", full_rows[1]["批准_描述"])
        self.assertEqual(workbook["导入预览"].max_row, 1)
