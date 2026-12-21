"""Shared identifiers for the review-only workbook and the standard uploader."""

PREVIEW_IDENTIFIER = "urn:tpm:reviewed-asset-preview:v1"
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
SUMMARY_KEYS = ("预检状态", "原始整改表 SHA-256", "审核表 SHA-256")


def is_review_preview(workbook) -> bool:
    # Older exports lack the identifier. A copied preview tab can also travel alone.
    companion_sheets = {FULL_APPROVAL_SHEET, PREFLIGHT_SUMMARY_SHEET}
    if (
        workbook.properties.identifier == PREVIEW_IDENTIFIER
        or workbook.worksheets[0].title.strip() == IMPORT_PREVIEW_SHEET
        or companion_sheets.issubset(workbook.sheetnames)
    ):
        return True

    # A renamed legacy export retains both structures. Neither alone is specific
    # enough to reject a standard upload with unrelated reference tabs.
    if len(workbook.worksheets) < 3:
        return False
    has_approvals = has_summary = False
    for sheet in workbook.worksheets[1:]:
        rows = tuple(sheet.iter_rows(
            max_row=len(SUMMARY_KEYS), max_col=len(FULL_APPROVAL_HEADERS), values_only=True
        ))
        if rows and rows[0] == FULL_APPROVAL_HEADERS:
            has_approvals = True
        if tuple(row[0] for row in rows) == SUMMARY_KEYS:
            has_summary = True
        if has_approvals and has_summary:
            return True
    return False
