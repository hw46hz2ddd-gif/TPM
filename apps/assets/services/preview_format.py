"""Shared identifiers for the review-only workbook and the standard uploader."""

PREVIEW_IDENTIFIER = "urn:tpm:reviewed-asset-preview:v1"
IMPORT_PREVIEW_SHEET = "导入预览"
FULL_APPROVAL_SHEET = "完整批准资产"
PREFLIGHT_SUMMARY_SHEET = "预检摘要"
PREFLIGHT_ISSUES_SHEET = "预检问题"


def is_review_preview(workbook) -> bool:
    # Older exports lack the identifier. A copied preview tab can also travel alone.
    companion_sheets = {FULL_APPROVAL_SHEET, PREFLIGHT_SUMMARY_SHEET}
    return (
        workbook.properties.identifier == PREVIEW_IDENTIFIER
        or workbook.worksheets[0].title.strip() == IMPORT_PREVIEW_SHEET
        or companion_sheets.issubset(workbook.sheetnames)
    )
