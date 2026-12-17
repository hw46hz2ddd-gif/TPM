"""Read-only validation of a checklist template against one static workbook."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO

from apps.common.workbooks import WorkbookReadError
from apps.maintenance.checklist_catalog import ChecklistCatalogItem, preflight_checklist_catalog


# Bump when the meaning of parsed catalog data changes.
PARSER_VERSION = "checklist-catalog-v1"


@dataclass(frozen=True)
class CatalogIdentity:
    sha256: str
    parser_version: str


@dataclass(frozen=True)
class _CatalogSource:
    identity: CatalogIdentity
    items: tuple[ChecklistCatalogItem, ...]


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    field: str
    reason: str
    sheet_name: str | None = None
    row_number: int | None = None


@dataclass(frozen=True)
class ValidationFailure:
    issues: tuple[ValidationIssue, ...]


def _read_catalog(data: bytes, *, filename: str) -> _CatalogSource | ValidationFailure:
    if not isinstance(data, bytes):
        return ValidationFailure((ValidationIssue("workbook", "file", "请提供不可变的工作簿字节。"),))

    try:
        preflight = preflight_checklist_catalog(BytesIO(data), filename=filename)
    except WorkbookReadError as exc:
        return ValidationFailure((ValidationIssue("workbook", "file", exc.reason),))

    # A partially invalid preflight can still contain unique items from valid rows.
    if not preflight.is_valid:
        issues = tuple(
            ValidationIssue("catalog", issue.field_name, issue.reason, issue.sheet_name, issue.row_number)
            for issue in preflight.issues
        )
        return ValidationFailure(issues)

    identity = CatalogIdentity(sha256(data).hexdigest(), PARSER_VERSION)
    return _CatalogSource(identity, preflight.items)
