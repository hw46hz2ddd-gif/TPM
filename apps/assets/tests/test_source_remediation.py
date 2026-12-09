import io
from datetime import datetime

from django.test import TestCase
from openpyxl import load_workbook

from apps.assets.models import Asset, AssetImportBatch, AssetImportIssue
from apps.assets.services.imports import InvalidWorkbook
from apps.assets.services.source_remediation import build_source_asset_remediation_workbook
from apps.assets.tests.test_source_preflight import SOURCE_HEADERS, source_workbook_bytes


APPROVAL_HEADERS = (
    "批准_Asset ID", "批准_父资产 ID", "批准_设备名称", "批准_型号", "批准_制造商",
    "批准_序列号", "批准_投用日期", "批准_关键度", "批准_个人责任人", "批准_位置",
    "批准_描述", "批准_型号标记", "批准_生产线", "批准_工序", "审核备注",
)


def edited_source(rows, *, omitted_header=None):
    workbook = load_workbook(io.BytesIO(source_workbook_bytes()))
    sheet = workbook["MD_Equipment"]
    sheet.delete_rows(3, sheet.max_row)
    for row in rows:
        sheet.append(row)
    if omitted_header:
        sheet.delete_cols(SOURCE_HEADERS.index(omitted_header) + 1)
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


def records(sheet):
    headers = [cell.value for cell in sheet[1]]
    return [dict(zip(headers, row)) for row in sheet.iter_rows(min_row=2, values_only=True)]


class SourceAssetRemediationTests(TestCase):
    def build(self, source=None, *, filename="source.xlsx"):
        result = build_source_asset_remediation_workbook(
            io.BytesIO(source if source is not None else source_workbook_bytes()),
            filename=filename,
        )
        self.assertIsInstance(result, bytes)
        workbook = load_workbook(io.BytesIO(result), data_only=False)
        self.addCleanup(workbook.close)
        return workbook

    def test_builds_three_sheet_workbook_with_blank_approval_columns(self):
        # Losing evidence, filling approvals, or writing database rows breaks this contract.
        workbook = self.build()

        self.assertEqual(workbook.sheetnames, ["说明与摘要", "资产确认", "重复冲突明细"])
        summary = dict(workbook["说明与摘要"].iter_rows(values_only=True))
        self.assertEqual(summary["源文件名"], "source.xlsx")
        self.assertEqual(summary["源数据行数"], 4)
        self.assertEqual(summary["占位行"], "2")
        self.assertEqual(summary["候选行数"], 3)
        self.assertEqual(summary["唯一资产数"], 2)
        self.assertEqual(summary["重复组数"], 1)
        self.assertEqual(summary["额外重复行数"], 1)
        self.assertEqual(summary["空关键度数"], 2)
        self.assertEqual(summary["责任人待确认数"], 3)
        self.assertEqual(summary["源责任部门值"], "ASSY\nGRI")
        self.assertIn("授权业务人员", summary["填写说明"])
        confirmation = workbook["资产确认"]
        rows = records(confirmation)
        self.assertEqual(len(rows), 2)
        self.assertEqual([row["规范化 ID"] for row in rows], ["a-1", "b-2"])
        self.assertEqual(rows[0]["源行号"], "3\n4")
        self.assertEqual(rows[0]["是否重复"], "是")
        self.assertEqual(rows[1]["是否重复"], "否")
        self.assertEqual(rows[0]["源候选_设备名称"], "Pump A\nPump A conflict")
        self.assertEqual(rows[0]["冲突字段"], "Asset ID\nAsset Name\nAsset Model\nCommissioning Date\nDepartment/Owner\nPhysical Location")
        self.assertEqual(tuple(cell.value for cell in confirmation[1])[-15:], APPROVAL_HEADERS)
        for row in rows:
            for header in APPROVAL_HEADERS:
                self.assertIsNone(row[header])
        detail = workbook["重复冲突明细"]
        self.assertEqual(tuple(cell.value for cell in detail[1]), ("规范化 ID", "源行号", "冲突字段", *SOURCE_HEADERS))
        detail_rows = records(detail)
        self.assertEqual([row["源行号"] for row in detail_rows], [3, 4])
        self.assertEqual([row["Asset Name"] for row in detail_rows], ["Pump A", "Pump A conflict"])
        for sheet in (confirmation, detail):
            self.assertEqual(sheet.freeze_panes, "A2")
            self.assertEqual(sheet.auto_filter.ref, sheet.dimensions)
            self.assertFalse(sheet.protection.sheet)
            for row in sheet.iter_rows(min_row=2):
                for cell in row:
                    if cell.value is not None:
                        self.assertTrue(cell.alignment.wrap_text)
        self.assertEqual(Asset.objects.count(), 0)
        self.assertEqual(AssetImportBatch.objects.count(), 0)
        self.assertEqual(AssetImportIssue.objects.count(), 0)

    def test_casefold_variants_share_one_confirmation_row_and_preserve_raw_ids(self):
        source = edited_source([(" A-1 ", None, "First"), ("a-1", None, "Second")])
        workbook = self.build(source)

        (row,) = records(workbook["资产确认"])
        self.assertEqual(row["规范化 ID"], "a-1")
        self.assertEqual(row["源 Asset ID"], "A-1\na-1")
        self.assertEqual(row["源行号"], "3\n4")
        self.assertEqual([row["Asset ID"] for row in records(workbook["重复冲突明细"])], ["A-1", "a-1"])

    def test_blank_asset_ids_remain_separate_unresolved_rows(self):
        source = edited_source([(None, None, "Missing one"), (" ", None, "Missing two")])
        workbook = self.build(source)

        rows = records(workbook["资产确认"])
        self.assertEqual([row["规范化 ID"] for row in rows], ["缺少 ID（源行 3）", "缺少 ID（源行 4）"])
        self.assertEqual([row["源行号"] for row in rows], ["3", "4"])
        self.assertEqual([row["是否重复"] for row in rows], ["否", "否"])
        self.assertEqual(workbook["重复冲突明细"].max_row, 1)
        summary = dict(workbook["说明与摘要"].iter_rows(values_only=True))
        self.assertEqual(summary["唯一资产数"], 0)
        self.assertEqual(summary["候选行数"], 2)

    def test_remediation_requires_all_twelve_source_headers(self):
        source = edited_source([("A-1",)], omitted_header="Serial Number")

        with self.assertRaisesRegex(InvalidWorkbook, "整改.*Serial Number"):
            self.build(source)

    def test_external_formula_prefixes_reopen_as_literal_text(self):
        source = edited_source([
            ("=asset", " +parent", "=1+1", "+model", "-maker", "@serial", None, None, "@owner", "location"),
            ("=asset", " +parent", "=1+1", "+model", "-maker", "@serial", None, None, "@owner", "location"),
        ])
        workbook = self.build(source, filename="=source.xlsx")

        expected = {"'=asset", "' +parent", "'=1+1", "'+model", "'-maker", "'@serial", "'@owner", "'=source.xlsx"}
        found = set()
        for sheet in workbook:
            for row in sheet:
                for cell in row:
                    self.assertNotEqual(cell.data_type, "f")
                    if cell.value in expected:
                        self.assertEqual(cell.data_type, "s")
                        found.add(cell.value)
        self.assertEqual(found, expected)
        self.assertEqual(records(workbook["资产确认"])[0]["源候选_设备名称"], "'=1+1")
        self.assertEqual(records(workbook["重复冲突明细"])[0]["Asset Name"], "'=1+1")

    def test_candidate_values_are_deduplicated_and_rendered_deterministically(self):
        source = edited_source([
            ("B-2", None, "Other"),
            ("A-1", None, "Same", None, None, None, datetime(2020, 2, 3)),
            ("A-1", None, "Same", None, None, None, 2020),
            ("A-1", None, "Different", None, None, None, 2020.5),
            ("A-1", None, "Same", None, None, None, True),
            ("A-1", None, "Same", None, None, None, 2020),
        ])
        workbook = self.build(source)

        rows = records(workbook["资产确认"])
        self.assertEqual([row["规范化 ID"] for row in rows], ["a-1", "b-2"])
        self.assertEqual(rows[0]["源候选_设备名称"], "Same\nDifferent")
        self.assertEqual(rows[0]["源候选_投用日期"], "2020-02-03 00:00:00\n2020\n2020.5\nTrue")
        self.assertEqual(rows[0]["源行号"], "4\n5\n6\n7\n8")
        self.assertEqual([row["源行号"] for row in records(workbook["重复冲突明细"])], [4, 5, 6, 7, 8])

    def test_xml_illegal_control_characters_are_replaced_with_visible_safe_text(self):
        # A filename can contain controls even though valid source XML cannot.
        workbook = self.build(filename="before\x00\x0b\x0c\ufffe\uffffafter.xlsx")

        summary = dict(workbook["说明与摘要"].iter_rows(values_only=True))
        self.assertEqual(summary["源文件名"], "before�����after.xlsx")

    def test_rejects_candidate_aggregate_over_excel_cell_text_limit(self):
        source = edited_source([
            ("A-1", *([None] * 9), "A" * 20_000),
            ("A-1", *([None] * 9), "B" * 20_000),
        ])

        with self.assertRaisesRegex(InvalidWorkbook, "32,767"):
            self.build(source)

    def test_rejects_source_text_exceeding_cell_limit_after_formula_escaping(self):
        source = edited_source([("A-1", *([None] * 9), "=" + "A" * 32_766)])

        with self.assertRaisesRegex(InvalidWorkbook, "32,767"):
            self.build(source)

    def test_preserves_text_at_final_literal_cell_length_limit(self):
        plain = "A" * 32_767
        escaped = "=" + "B" * 32_765
        source = edited_source([
            ("A-1", *([None] * 9), plain),
            ("B-2", *([None] * 9), escaped),
        ])

        rows = records(self.build(source)["资产确认"])

        self.assertEqual(rows[0]["源候选_描述"], plain)
        self.assertEqual(rows[1]["源候选_描述"], "'" + escaped)
