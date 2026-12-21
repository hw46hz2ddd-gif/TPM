import io
import hashlib

from apps.assets.services.imports import CHINESE_HEADERS, InvalidWorkbook
from apps.assets.services.preview_format import (
    FULL_APPROVAL_SHEET,
    IMPORT_PREVIEW_SHEET,
    PREFLIGHT_ISSUES_SHEET,
    PREFLIGHT_SUMMARY_SHEET,
    PREVIEW_IDENTIFIER,
)
from apps.assets.services.reviewed_asset_preflight import ReviewedAssetPreflight
from apps.assets.services.source_remediation import _safe_value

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
ISSUE_HEADERS = ("类型", "源行", "Asset ID", "字段", "原值", "原因")


def _append_literal_row(sheet, values, *, allow_oversized_marker: bool = False) -> None:
    safe_values = []
    for value in values:
        safe_value = _safe_value(_literal_scalar(value))
        if isinstance(safe_value, str) and len(safe_value) > 32_767:
            if not allow_oversized_marker:
                raise InvalidWorkbook("预检工作簿单元格文本超过 Excel 32,767 字符上限。")
            digest = hashlib.sha256(safe_value.encode("utf-8")).hexdigest()
            safe_value = f"[超长文本未写入：{len(safe_value)} 字符；SHA-256: {digest}]"
        safe_values.append(safe_value)
    safe_values = tuple(safe_values)
    sheet.append(safe_values)


def _literal_scalar(value):
    text = getattr(value, "text", None)
    if isinstance(text, str):
        return text
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    from datetime import date, datetime, time, timedelta

    if isinstance(value, (date, datetime, time, timedelta)):
        return value
    return f"[非字面量对象: {type(value).__name__}]"


def _approval_values(approval) -> tuple[object, ...]:
    raw_values = approval.raw_approval_values
    return (
        approval.normalized_id,
        "\n".join(str(row_number) for row_number in approval.source_row_numbers),
        "是" if approval.is_duplicate else "否",
        *raw_values[:7],
        approval.commissioning_year,
        *raw_values[7:],
    )


def _summary_rows(result: ReviewedAssetPreflight):
    criticality = dict(result.criticality_counts)
    return (
        ("预检状态", "可生成导入预览" if result.ready_for_import_preview else "阻止导入预览"),
        ("原始整改表 SHA-256", result.pristine_sha256),
        ("审核表 SHA-256", result.reviewed_sha256),
        ("批准资产数", len(result.approvals)),
        ("源确认行数", result.source_row_count),
        ("重复 ID 组", result.duplicate_group_count),
        ("关键度 A", criticality.get("A", 0)),
        ("关键度 B", criticality.get("B", 0)),
        ("关键度 C", criticality.get("C", 0)),
        ("空父资产 ID", result.blank_parent_count),
        ("空序列号例外", result.blank_serial_count),
        ("阻断问题数", len(result.issues)),
        ("接受例外数", len(result.accepted_exceptions)),
        (
            "导入限制",
            "本文件仅供核对。九列预览不含关键度、序列号、父资产等完整资料。请使用原始整改表和审核表走受控导入流程。",
        ),
        ("数据库导入", "未执行数据库导入"),
    )


def _format_sheets(workbook) -> None:
    from openpyxl.styles import Alignment

    for sheet in workbook:
        for row in sheet.iter_rows():
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
    for sheet_name in (IMPORT_PREVIEW_SHEET, FULL_APPROVAL_SHEET, PREFLIGHT_ISSUES_SHEET):
        sheet = workbook[sheet_name]
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions


def build_reviewed_asset_import_preview(result: ReviewedAssetPreflight) -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    workbook.properties.identifier = PREVIEW_IDENTIFIER
    blocked = not result.ready_for_import_preview
    try:
        preview = workbook.active
        preview.title = IMPORT_PREVIEW_SHEET
        _append_literal_row(preview, tuple(CHINESE_HEADERS.values()))
        if result.ready_for_import_preview:
            for approval in result.approvals:
                _append_literal_row(preview, approval.import_values())

        full = workbook.create_sheet(FULL_APPROVAL_SHEET)
        _append_literal_row(full, FULL_APPROVAL_HEADERS)
        for approval in result.approvals:
            _append_literal_row(
                full,
                _approval_values(approval),
                allow_oversized_marker=blocked,
            )

        summary = workbook.create_sheet(PREFLIGHT_SUMMARY_SHEET)
        for row in _summary_rows(result):
            _append_literal_row(summary, row, allow_oversized_marker=blocked)

        issues = workbook.create_sheet(PREFLIGHT_ISSUES_SHEET)
        _append_literal_row(issues, ISSUE_HEADERS)
        for issue in result.issues:
            _append_literal_row(
                issues,
                (
                    "阻断问题",
                    issue.row_number,
                    issue.asset_id,
                    issue.field_name,
                    issue.original_value,
                    issue.reason,
                ),
                allow_oversized_marker=blocked,
            )

        _format_sheets(workbook)
        buffer = io.BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()
    finally:
        workbook.close()
