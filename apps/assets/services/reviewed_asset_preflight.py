import hashlib
import io
from dataclasses import dataclass
from typing import BinaryIO

from apps.assets.services.imports import InvalidWorkbook
from apps.assets.services.source_remediation import (
    CONFIRMATION_HEADERS,
    CONFIRMATION_SHEET,
    DUPLICATE_HEADERS,
    DUPLICATE_SHEET,
    SUMMARY_SHEET,
)
from apps.common.workbooks import WorkbookReadError, open_xlsx_workbook


@dataclass(frozen=True)
class ReviewedAssetIssue:
    row_number: int | None
    asset_id: str
    field_name: str
    original_value: str
    reason: str


@dataclass(frozen=True)
class ReviewedAssetException:
    row_number: int | None
    asset_id: str
    field_name: str
    original_value: str
    reason: str


@dataclass(frozen=True)
class ReviewedAssetApproval:
    row_number: int
    normalized_id: str
    source_row_numbers: tuple[int, ...]
    is_duplicate: bool
    asset_code: str
    parent_asset_code: str
    name: str
    model: str
    manufacturer: str
    serial_number: str
    commissioning_value: object
    commissioning_year: int | None
    criticality: str
    owner_name: str
    location: str
    description: str
    model_mark: str
    production_line: str
    process: str
    review_note: str


@dataclass(frozen=True)
class ReviewedAssetPreflight:
    pristine_sha256: str
    reviewed_sha256: str
    approvals: tuple[ReviewedAssetApproval, ...]
    issues: tuple[ReviewedAssetIssue, ...]
    accepted_exceptions: tuple[ReviewedAssetException, ...]
    source_row_count: int
    duplicate_group_count: int
    criticality_counts: tuple[tuple[str, int], ...]
    blank_parent_count: int
    blank_serial_count: int

    @property
    def ready_for_import_preview(self) -> bool:
        return not self.issues


_EXPECTED_SHEETS = [SUMMARY_SHEET, CONFIRMATION_SHEET, DUPLICATE_SHEET]
_APPROVAL_FIELDS = {
    "批准_Asset ID": "asset_code",
    "批准_父资产 ID": "parent_asset_code",
    "批准_设备名称": "name",
    "批准_型号": "model",
    "批准_制造商": "manufacturer",
    "批准_序列号": "serial_number",
    "批准_投用日期": "commissioning_value",
    "批准_关键度": "criticality",
    "批准_个人责任人": "owner_name",
    "批准_位置": "location",
    "批准_描述": "description",
    "批准_型号标记": "model_mark",
    "批准_生产线": "production_line",
    "批准_工序": "process",
    "审核备注": "review_note",
}


def _read_bytes(stream: BinaryIO, filename: str) -> bytes:
    try:
        stream.seek(0)
        return stream.read()
    except Exception as exc:
        raise InvalidWorkbook("无法打开工作簿，请检查文件格式。", original_value=filename) from exc


def _open(content: bytes, filename: str):
    try:
        return open_xlsx_workbook(io.BytesIO(content), filename=filename)
    except WorkbookReadError as exc:
        raise InvalidWorkbook(exc.reason, original_value=exc.original_value) from exc


def _stored_rows(sheet):
    sheet.reset_dimensions()
    return tuple(tuple(row) for row in sheet.iter_rows())


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _source_rows(value: object) -> tuple[int, ...]:
    rows = []
    for item in _text(value).splitlines():
        try:
            rows.append(int(item))
        except ValueError:
            continue
    return tuple(rows)


def _approval_from_row(row_number: int, values: dict[str, object]) -> ReviewedAssetApproval:
    fields = {
        target: values.get(header)
        for header, target in _APPROVAL_FIELDS.items()
    }
    return ReviewedAssetApproval(
        row_number=row_number,
        normalized_id=_text(values.get("规范化 ID")),
        source_row_numbers=_source_rows(values.get("源行号")),
        is_duplicate=_text(values.get("是否重复")) == "是",
        asset_code=_text(fields["asset_code"]),
        parent_asset_code=_text(fields["parent_asset_code"]),
        name=_text(fields["name"]),
        model=_text(fields["model"]),
        manufacturer=_text(fields["manufacturer"]),
        serial_number=_text(fields["serial_number"]),
        commissioning_value=fields["commissioning_value"],
        commissioning_year=None,
        criticality=_text(fields["criticality"]),
        owner_name=_text(fields["owner_name"]),
        location=_text(fields["location"]),
        description=_text(fields["description"]),
        model_mark=_text(fields["model_mark"]),
        production_line=_text(fields["production_line"]),
        process=_text(fields["process"]),
        review_note=_text(fields["review_note"]),
    )


def _cell_signature(cell) -> tuple[type, object, str]:
    return (type(cell.value), cell.value, cell.data_type)


def _row_asset_id(row) -> str:
    if not row:
        return ""
    return _text(row[0].value)


def _compare_evidence(
    pristine_rows,
    reviewed_rows,
    *,
    sheet_name: str,
    headers: tuple[str, ...],
    column_count: int,
) -> list[ReviewedAssetIssue]:
    issues = []
    pristine_data = pristine_rows[1:]
    reviewed_data = reviewed_rows[1:]
    common_count = min(len(pristine_data), len(reviewed_data))
    for offset in range(common_count):
        pristine_row = pristine_data[offset]
        reviewed_row = reviewed_data[offset]
        for column_index in range(column_count):
            pristine_cell = pristine_row[column_index] if column_index < len(pristine_row) else None
            reviewed_cell = reviewed_row[column_index] if column_index < len(reviewed_row) else None
            pristine_signature = (
                _cell_signature(pristine_cell) if pristine_cell is not None else (type(None), None, "n")
            )
            reviewed_signature = (
                _cell_signature(reviewed_cell) if reviewed_cell is not None else (type(None), None, "n")
            )
            if pristine_signature == reviewed_signature:
                continue
            reviewed_value = reviewed_cell.value if reviewed_cell is not None else None
            issues.append(
                ReviewedAssetIssue(
                    row_number=offset + 2,
                    asset_id=_row_asset_id(reviewed_row),
                    field_name=f"{sheet_name}!{headers[column_index]}",
                    original_value="" if reviewed_value is None else str(reviewed_value),
                    reason="源证据单元格与原始整改表不一致（包括存储类型或公式类型）。",
                )
            )
    for offset in range(common_count, len(pristine_data)):
        issues.append(
            ReviewedAssetIssue(
                row_number=offset + 2,
                asset_id=_row_asset_id(pristine_data[offset]),
                field_name=sheet_name,
                original_value="",
                reason="源证据缺少行。",
            )
        )
    for offset in range(common_count, len(reviewed_data)):
        issues.append(
            ReviewedAssetIssue(
                row_number=offset + 2,
                asset_id=_row_asset_id(reviewed_data[offset]),
                field_name=sheet_name,
                original_value="",
                reason="源证据包含额外行。",
            )
        )
    return issues


def preflight_reviewed_asset_workbook(
    pristine_file: BinaryIO,
    reviewed_file: BinaryIO,
    *,
    pristine_filename: str,
    reviewed_filename: str,
) -> ReviewedAssetPreflight:
    pristine_content = _read_bytes(pristine_file, pristine_filename)
    reviewed_content = _read_bytes(reviewed_file, reviewed_filename)
    pristine = _open(pristine_content, pristine_filename)
    reviewed = _open(reviewed_content, reviewed_filename)
    try:
        for workbook, filename in (
            (pristine, pristine_filename),
            (reviewed, reviewed_filename),
        ):
            if workbook.sheetnames != _EXPECTED_SHEETS:
                raise InvalidWorkbook(
                    "整改工作簿工作表名称或顺序不正确。",
                    original_value=filename,
                )

        pristine_confirmation = _stored_rows(pristine[CONFIRMATION_SHEET])
        reviewed_confirmation = _stored_rows(reviewed[CONFIRMATION_SHEET])
        pristine_duplicates = _stored_rows(pristine[DUPLICATE_SHEET])
        reviewed_duplicates = _stored_rows(reviewed[DUPLICATE_SHEET])
        for rows, expected, filename in (
            (pristine_confirmation, CONFIRMATION_HEADERS, pristine_filename),
            (reviewed_confirmation, CONFIRMATION_HEADERS, reviewed_filename),
            (pristine_duplicates, DUPLICATE_HEADERS, pristine_filename),
            (reviewed_duplicates, DUPLICATE_HEADERS, reviewed_filename),
        ):
            headers = tuple(cell.value for cell in rows[0]) if rows else ()
            if headers != expected:
                raise InvalidWorkbook("整改工作簿表头不正确。", original_value=filename)

        headers = tuple(cell.value for cell in reviewed_confirmation[0])
        approvals = tuple(
            _approval_from_row(
                row_number,
                dict(zip(headers, (cell.value for cell in row))),
            )
            for row_number, row in enumerate(reviewed_confirmation[1:], start=2)
        )
        evidence_issues = [
            *_compare_evidence(
                pristine_confirmation,
                reviewed_confirmation,
                sheet_name=CONFIRMATION_SHEET,
                headers=CONFIRMATION_HEADERS[:16],
                column_count=16,
            ),
            *_compare_evidence(
                pristine_duplicates,
                reviewed_duplicates,
                sheet_name=DUPLICATE_SHEET,
                headers=DUPLICATE_HEADERS,
                column_count=len(DUPLICATE_HEADERS),
            ),
        ]
        approval_issues = tuple(
            ReviewedAssetIssue(
                row_number=approval.row_number,
                asset_id=approval.asset_code or approval.normalized_id,
                field_name="批准字段",
                original_value="",
                reason="审批字段未完整填写。",
            )
            for approval in approvals
            if any(
                not value
                for value in (
                    approval.asset_code,
                    approval.name,
                    approval.model,
                    approval.manufacturer,
                    approval.criticality,
                    approval.owner_name,
                    approval.location,
                    approval.description,
                    approval.model_mark,
                    approval.production_line,
                    approval.process,
                )
            )
            or approval.commissioning_value is None
        )
        issues = tuple(evidence_issues) + approval_issues
        return ReviewedAssetPreflight(
            pristine_sha256=hashlib.sha256(pristine_content).hexdigest(),
            reviewed_sha256=hashlib.sha256(reviewed_content).hexdigest(),
            approvals=approvals,
            issues=issues,
            accepted_exceptions=(),
            source_row_count=len(approvals),
            duplicate_group_count=sum(approval.is_duplicate for approval in approvals),
            criticality_counts=(("A", 0), ("B", 0), ("C", 0)),
            blank_parent_count=sum(not approval.parent_asset_code for approval in approvals),
            blank_serial_count=sum(not approval.serial_number for approval in approvals),
        )
    finally:
        pristine.close()
        reviewed.close()
