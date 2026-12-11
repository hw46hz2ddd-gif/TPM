import io

from apps.assets.services.imports import CHINESE_HEADERS, InvalidWorkbook
from apps.assets.services.reviewed_asset_preflight import ReviewedAssetPreflight
from apps.assets.services.source_remediation import _safe_value

IMPORT_PREVIEW_SHEET = "导入预览"
FULL_APPROVAL_SHEET = "完整批准资产"
PREFLIGHT_SUMMARY_SHEET = "预检摘要"
PREFLIGHT_ISSUES_SHEET = "预检问题"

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


def _append_literal_row(sheet, values) -> None:
    safe_values = tuple(_safe_value(value) for value in values)
    if any(isinstance(value, str) and len(value) > 32_767 for value in safe_values):
        raise InvalidWorkbook("预检工作簿单元格文本超过 Excel 32,767 字符上限。")
    sheet.append(safe_values)


def _approval_values(approval) -> tuple[object, ...]:
    return (
        approval.normalized_id,
        "\n".join(str(row_number) for row_number in approval.source_row_numbers),
        "是" if approval.is_duplicate else "否",
        approval.asset_code,
        approval.parent_asset_code,
        approval.name,
        approval.model,
        approval.manufacturer,
        approval.serial_number,
        approval.commissioning_value,
        approval.commissioning_year,
        approval.criticality,
        approval.owner_name,
        approval.location,
        approval.description,
        approval.model_mark,
        approval.production_line,
        approval.process,
        approval.review_note,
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
            "当前模型不支持字段",
            "关键度、序列号、描述、型号标记、父资产层级、审核备注及来源证明不会由当前 Asset 模型存储。",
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
            _append_literal_row(full, _approval_values(approval))

        summary = workbook.create_sheet(PREFLIGHT_SUMMARY_SHEET)
        for row in _summary_rows(result):
            _append_literal_row(summary, row)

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
            )

        _format_sheets(workbook)
        buffer = io.BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()
    finally:
        workbook.close()
