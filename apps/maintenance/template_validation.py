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


@dataclass(frozen=True)
class ReviewEvidence:
    """Simulated decision data. Authentication and current-round checks belong upstream."""

    stage: str
    identity: CatalogIdentity
    round_no: int
    passed: bool
    reference: str


def _review_issues(
    identity: CatalogIdentity,
    *,
    engineering: ReviewEvidence | None,
    business: ReviewEvidence | None,
) -> tuple[ValidationIssue, ...]:
    issues = []
    valid_rounds = set()
    for stage, label, evidence in (
        ("engineering", "工程复核", engineering),
        ("business", "业务批准", business),
    ):
        if evidence is None:
            issues.append(ValidationIssue("review", stage, f"缺少{label}凭证。"))
            continue
        if evidence.stage != stage:
            issues.append(ValidationIssue("review", f"{stage}.stage", f"此处需要{label}凭证。"))
        if evidence.identity != identity:
            issues.append(ValidationIssue("review", f"{stage}.identity", f"{label}凭证与目录版本不符。"))
        if type(evidence.round_no) is int and evidence.round_no > 0:
            valid_rounds.add(evidence.round_no)
        else:
            issues.append(ValidationIssue("review", f"{stage}.round_no", "送审轮次必须为正整数。"))
        if evidence.passed is not True:
            issues.append(ValidationIssue("review", f"{stage}.passed", f"{label}未通过。"))
        if not isinstance(evidence.reference, str) or not evidence.reference.strip():
            issues.append(ValidationIssue("review", f"{stage}.reference", f"请填写{label}凭证引用。"))

    if len(valid_rounds) > 1:
        issues.append(ValidationIssue("review", "review.round_no", "工程复核与业务批准必须属于同一送审轮次。"))
    return tuple(issues)


@dataclass(frozen=True)
class TemplateReference:
    identity: CatalogIdentity
    task_id: str


@dataclass(frozen=True)
class TemplateSelection:
    identity: CatalogIdentity
    items: tuple[ChecklistCatalogItem, ...]


def validate_template(
    data: bytes,
    *,
    filename: str,
    engineering: ReviewEvidence | None,
    business: ReviewEvidence | None,
    references: tuple[TemplateReference, ...],
) -> TemplateSelection | ValidationFailure:
    """Validate one draft in order. A selection grants no approval or scheduling rights."""
    source = _read_catalog(data, filename=filename)
    if isinstance(source, ValidationFailure):
        return source

    review_issues = _review_issues(source.identity, engineering=engineering, business=business)
    if review_issues:
        return ValidationFailure(review_issues)

    catalog = {item.task_id.strip().casefold(): item for item in source.items}
    first_positions: dict[str, int] = {}
    selected = []
    issues = []
    for index, ref in enumerate(references or ()):
        path = f"references[{index}]"
        if ref.identity != source.identity:
            issues.append(ValidationIssue("version", f"{path}.identity", "项目引用的目录版本不符。"))
            continue

        field = f"{path}.task_id"
        if not isinstance(ref.task_id, str):
            issues.append(ValidationIssue("invalid", field, "任务编号必须是文本。"))
            continue
        key = ref.task_id.strip().casefold()
        if not key:
            issues.append(ValidationIssue("blank", field, "任务编号不能为空。"))
        elif key not in catalog:
            issues.append(ValidationIssue("unknown", field, "当前目录中没有此任务编号。"))
        elif key in first_positions:
            reason = f"任务编号与 references[{first_positions[key]}] 重复。"
            issues.append(ValidationIssue("duplicate", field, reason))
        else:
            first_positions[key] = index
            selected.append(catalog[key])

    if issues:
        return ValidationFailure(tuple(issues))
    if not selected:
        return ValidationFailure((ValidationIssue("empty", "references", "模板至少需要一个检查项。"),))
    return TemplateSelection(source.identity, tuple(selected))
