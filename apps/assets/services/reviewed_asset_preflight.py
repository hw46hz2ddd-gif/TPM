import hashlib
import io
from dataclasses import dataclass
from typing import BinaryIO

from django.core.exceptions import ValidationError

from apps.assets.services.asset_approval_evidence import normalize_approved_text
from apps.assets.services.imports import InvalidWorkbook, parse_commissioning_year
from apps.assets.services.source_remediation import (
    APPROVAL_HEADERS,
    CONFIRMATION_HEADERS,
    CONFIRMATION_SHEET,
    DUPLICATE_HEADERS,
    DUPLICATE_SHEET,
    SUMMARY_SHEET,
    _safe_value,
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
    raw_approval_values: tuple[object, ...]

    def import_values(self) -> tuple[object, ...]:
        return (
            self.asset_code,
            self.name,
            self.model,
            self.location,
            self.commissioning_year,
            self.owner_name,
            self.production_line,
            self.process,
            self.manufacturer,
        )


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
_APPROVAL_START = len(CONFIRMATION_HEADERS) - len(APPROVAL_HEADERS)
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
    from openpyxl.worksheet._reader import WorkSheetParser

    rows = []
    with sheet._get_source() as source:
        parser = WorkSheetParser(
            source,
            sheet._shared_strings,
            data_only=sheet.parent.data_only,
            epoch=sheet.parent.epoch,
            date_formats=sheet.parent._date_formats,
            timedelta_formats=sheet.parent._timedelta_formats,
        )
        for _row_number, stored_cells in parser.parse():
            if not stored_cells:
                rows.append(())
                continue
            max_column = max(cell["column"] for cell in stored_cells)
            rows.append(sheet._get_row(stored_cells, 1, max_column, False))
    return tuple(rows)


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


def _literal_cell_value(cell) -> object:
    if cell is None:
        return None
    value = cell.value
    if cell.data_type != "f":
        return value
    text = getattr(value, "text", None)
    if isinstance(text, str):
        return text
    if isinstance(value, str):
        return value
    return f"[公式对象: {type(value).__name__}]"


def _approval_text(
    value: object,
    *,
    row_number: int,
    asset_id: str,
    field_name: str,
) -> tuple[str, ReviewedAssetIssue | None]:
    try:
        return normalize_approved_text(value), None
    except ValidationError:
        fallback = _text(value)
        return fallback, ReviewedAssetIssue(
            row_number=row_number,
            asset_id=asset_id or fallback,
            field_name=field_name,
            original_value=fallback,
            reason="批准值类型不受支持，无法生成 Version 1 批准证据。",
        )


def _approval_from_row(
    row_number: int,
    cells_by_header: dict[str, object],
) -> tuple[ReviewedAssetApproval, tuple[ReviewedAssetIssue, ...]]:
    raw_values = tuple(
        _literal_cell_value(cells_by_header.get(header))
        for header in APPROVAL_HEADERS
    )
    values = {
        header: _literal_cell_value(cell)
        for header, cell in cells_by_header.items()
    }
    fields = {
        target: values.get(header)
        for header, target in _APPROVAL_FIELDS.items()
    }
    fallback_asset_id = _text(fields["asset_code"])
    asset_code, asset_code_issue = _approval_text(
        fields["asset_code"],
        row_number=row_number,
        asset_id=fallback_asset_id,
        field_name="批准_Asset ID",
    )
    parent_asset_code, parent_issue = _approval_text(
        fields["parent_asset_code"],
        row_number=row_number,
        asset_id=asset_code,
        field_name="批准_父资产 ID",
    )
    review_note, review_note_issue = _approval_text(
        fields["review_note"],
        row_number=row_number,
        asset_id=asset_code,
        field_name="审核备注",
    )
    approval = ReviewedAssetApproval(
        row_number=row_number,
        normalized_id=_text(values.get("规范化 ID")),
        source_row_numbers=_source_rows(values.get("源行号")),
        is_duplicate=_text(values.get("是否重复")) == "是",
        asset_code=asset_code,
        parent_asset_code=parent_asset_code,
        name=_text(fields["name"]),
        model=_text(fields["model"]),
        manufacturer=_text(fields["manufacturer"]),
        serial_number=_text(fields["serial_number"]),
        commissioning_value=fields["commissioning_value"],
        commissioning_year=parse_commissioning_year(fields["commissioning_value"]),
        criticality=_text(fields["criticality"]),
        owner_name=_text(fields["owner_name"]),
        location=_text(fields["location"]),
        description=_text(fields["description"]),
        model_mark=_text(fields["model_mark"]),
        production_line=_text(fields["production_line"]),
        process=_text(fields["process"]),
        review_note=review_note,
        raw_approval_values=raw_values,
    )
    projection_issues = tuple(
        issue
        for issue in (asset_code_issue, parent_issue, review_note_issue)
        if issue is not None
    )
    return approval, projection_issues


def _cell_signature(cell) -> tuple[type, object, str]:
    return (type(cell.value), cell.value, cell.data_type)


def _row_asset_id(row) -> str:
    if not row:
        return ""
    return _text(row[0].value)


def _row_number(row, fallback: int) -> int:
    for cell in row:
        if getattr(cell, "row", None) is not None:
            return cell.row
    return fallback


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
        pristine_row_number = _row_number(pristine_row, offset + 2)
        reviewed_row_number = _row_number(reviewed_row, offset + 2)
        if pristine_row_number != reviewed_row_number:
            issues.append(
                ReviewedAssetIssue(
                    row_number=reviewed_row_number,
                    asset_id=_row_asset_id(reviewed_row),
                    field_name=sheet_name,
                    original_value=str(reviewed_row_number),
                    reason="源证据行坐标与原始整改表不一致。",
                )
            )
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
                    row_number=reviewed_row_number,
                    asset_id=_row_asset_id(reviewed_row),
                    field_name=f"{sheet_name}!{headers[column_index] if column_index < len(headers) else f'列{column_index + 1}'}",
                    original_value="" if reviewed_value is None else str(reviewed_value),
                    reason="源证据单元格与原始整改表不一致（包括存储类型或公式类型）。",
                )
            )
    for offset in range(common_count, len(pristine_data)):
        issues.append(
            ReviewedAssetIssue(
                row_number=_row_number(pristine_data[offset], offset + 2),
                asset_id=_row_asset_id(pristine_data[offset]),
                field_name=sheet_name,
                original_value="",
                reason="源证据缺少行。",
            )
        )
    for offset in range(common_count, len(reviewed_data)):
        issues.append(
            ReviewedAssetIssue(
                row_number=_row_number(reviewed_data[offset], offset + 2),
                asset_id=_row_asset_id(reviewed_data[offset]),
                field_name=sheet_name,
                original_value="",
                reason="源证据包含额外行。",
            )
        )
    return issues


_REQUIRED_APPROVALS = (
    ("asset_code", "批准_Asset ID"),
    ("name", "批准_设备名称"),
    ("model", "批准_型号"),
    ("manufacturer", "批准_制造商"),
    ("commissioning_value", "批准_投用日期"),
    ("criticality", "批准_关键度"),
    ("owner_name", "批准_个人责任人"),
    ("location", "批准_位置"),
    ("description", "批准_描述"),
    ("model_mark", "批准_型号标记"),
    ("production_line", "批准_生产线"),
    ("process", "批准_工序"),
)
_CURRENT_MODEL_TEXT = (
    ("asset_code", "批准_Asset ID"),
    ("name", "批准_设备名称"),
    ("model", "批准_型号"),
    ("manufacturer", "批准_制造商"),
    ("owner_name", "批准_个人责任人"),
    ("location", "批准_位置"),
    ("production_line", "批准_生产线"),
    ("process", "批准_工序"),
)


def _approval_issues(
    approvals: tuple[ReviewedAssetApproval, ...],
    invalid_cells: set[tuple[int, str]],
) -> tuple[list[ReviewedAssetIssue], list[ReviewedAssetException]]:
    issues = []
    accepted_exceptions = []
    seen_ids: set[str] = set()
    seen_serialized_ids: set[str] = set()
    for approval in approvals:
        for attribute, label in _REQUIRED_APPROVALS:
            value = getattr(approval, attribute)
            if value is None or (isinstance(value, str) and not value.strip()):
                issues.append(
                    ReviewedAssetIssue(
                        approval.row_number,
                        approval.asset_code or approval.normalized_id,
                        label,
                        "",
                        "批准字段不能为空。",
                    )
                )
        normalized_asset_id = approval.asset_code.strip().casefold()
        if normalized_asset_id:
            if normalized_asset_id in seen_ids:
                issues.append(
                    ReviewedAssetIssue(
                        approval.row_number,
                        approval.asset_code,
                        "批准_Asset ID",
                        approval.asset_code,
                        "批准 Asset ID 按批准证据文本投影、去除首尾空白及 Unicode casefold 后必须唯一。",
                    )
                )
            seen_ids.add(normalized_asset_id)
        serialized_asset_id = _safe_value(approval.asset_code)
        serialized_id_key = serialized_asset_id.strip().casefold()
        if serialized_id_key:
            if serialized_id_key in seen_serialized_ids:
                issues.append(
                    ReviewedAssetIssue(
                        approval.row_number,
                        approval.asset_code,
                        "批准_Asset ID",
                        approval.asset_code,
                        "批准 Asset ID 序列化为 Excel 字面量后必须仍然唯一。",
                    )
                )
            seen_serialized_ids.add(serialized_id_key)
        if approval.criticality and approval.criticality not in {"A", "B", "C"}:
            issues.append(
                ReviewedAssetIssue(
                    approval.row_number,
                    approval.asset_code,
                    "批准_关键度",
                    approval.criticality,
                    "批准关键度只能为 A、B 或 C。",
                )
            )
        if approval.commissioning_value is not None and approval.commissioning_year is None:
            issues.append(
                ReviewedAssetIssue(
                    approval.row_number,
                    approval.asset_code,
                    "批准_投用日期",
                    str(approval.commissioning_value),
                    "批准投用日期必须符合现有导入器的正整数年份规则。",
                )
            )
        for attribute, label in _CURRENT_MODEL_TEXT:
            value = getattr(approval, attribute)
            serialized_value = _safe_value(value)
            if len(serialized_value) > 255:
                issues.append(
                    ReviewedAssetIssue(
                        approval.row_number,
                        approval.asset_code,
                        label,
                        value,
                        "当前设备模型字段序列化后最多允许 255 个字符。",
                    )
                )
        for label, value in zip(APPROVAL_HEADERS, approval.raw_approval_values):
            serialized_value = _safe_value(value)
            if isinstance(serialized_value, str) and len(serialized_value) > 32_767:
                issues.append(
                    ReviewedAssetIssue(
                        approval.row_number,
                        approval.asset_code,
                        label,
                        value,
                        "批准值超过 Excel 32,767 字符上限。",
                    )
                )
        note_is_static = bool(approval.review_note) and (
            approval.row_number,
            "审核备注",
        ) not in invalid_cells
        if approval.is_duplicate and not note_is_static:
            issues.append(
                ReviewedAssetIssue(
                    approval.row_number,
                    approval.asset_code or approval.normalized_id,
                    "审核备注",
                    approval.review_note,
                    "重复源数据组必须填写非空静态审核备注。",
                )
            )
        if not approval.serial_number:
            if not note_is_static:
                issues.append(
                    ReviewedAssetIssue(
                        approval.row_number,
                        approval.asset_code or approval.normalized_id,
                        "批准_序列号",
                        "",
                        "空序列号仅在审核备注为非空静态文本时可作为例外接受。",
                    )
                )
            else:
                accepted_exceptions.append(
                    ReviewedAssetException(
                        approval.row_number,
                        approval.asset_code,
                        "批准_序列号",
                        "",
                        "序列号留空，并由审核备注明确接受。",
                    )
                )

    approvals_by_id = {
        approval.asset_code.strip().casefold(): approval
        for approval in approvals
        if approval.asset_code.strip()
    }
    parent_edges: dict[str, str] = {}
    for approval in approvals:
        child_id = approval.asset_code.strip().casefold()
        parent_id = approval.parent_asset_code.strip().casefold()
        if not parent_id or not child_id:
            continue
        if parent_id not in approvals_by_id:
            issues.append(
                ReviewedAssetIssue(
                    approval.row_number,
                    approval.asset_code,
                    "批准_父资产 ID",
                    approval.parent_asset_code,
                    "父资产 ID 必须引用另一条已批准资产。",
                )
            )
            continue
        if parent_id == child_id:
            issues.append(
                ReviewedAssetIssue(
                    approval.row_number,
                    approval.asset_code,
                    "批准_父资产 ID",
                    approval.parent_asset_code,
                    "资产不能引用自身作为父资产。",
                )
            )
            continue
        parent_edges[child_id] = parent_id

    colors: dict[str, int] = {}
    stack: list[str] = []
    cycle_ids: set[str] = set()

    def visit(asset_id: str) -> None:
        colors[asset_id] = 1
        stack.append(asset_id)
        parent_id = parent_edges.get(asset_id)
        if parent_id is not None:
            if colors.get(parent_id, 0) == 0:
                visit(parent_id)
            elif colors.get(parent_id) == 1:
                cycle_ids.update(stack[stack.index(parent_id):])
        stack.pop()
        colors[asset_id] = 2

    for asset_id in parent_edges:
        if colors.get(asset_id, 0) == 0:
            visit(asset_id)
    for asset_id in sorted(cycle_ids):
        approval = approvals_by_id[asset_id]
        issues.append(
            ReviewedAssetIssue(
                approval.row_number,
                approval.asset_code,
                "批准_父资产 ID",
                approval.parent_asset_code,
                "父资产关系不能形成循环。",
            )
        )
    return issues, accepted_exceptions


def _approval_cell_issues(rows) -> tuple[list[ReviewedAssetIssue], set[tuple[int, str]]]:
    if not rows:
        return [], set()
    headers = tuple(cell.value for cell in rows[0])
    issues = []
    invalid_cells = set()
    for fallback_row_number, row in enumerate(rows[1:], start=2):
        row_number = _row_number(row, fallback_row_number)
        row_values = dict(zip(headers, (cell.value for cell in row)))
        asset_id = _text(row_values.get("批准_Asset ID") or row_values.get("规范化 ID"))
        for column_index, header in enumerate(headers):
            if header not in _APPROVAL_FIELDS or column_index >= len(row):
                continue
            cell = row[column_index]
            if cell.data_type not in {"f", "e"}:
                continue
            invalid_cells.add((row_number, header))
            issues.append(
                ReviewedAssetIssue(
                    row_number,
                    asset_id,
                    header,
                    _text(cell.value),
                    "批准字段和审核备注不接受公式单元格，请填写静态值。"
                    if cell.data_type == "f"
                    else "批准字段和审核备注不接受 Excel 错误值，请修正后重试。",
                )
            )
    return issues, invalid_cells


def _contains_value(cell) -> bool:
    value = _literal_cell_value(cell)
    return value is not None and (not isinstance(value, str) or bool(value.strip()))


def _validate_workbook_role(
    workbook,
    *,
    filename: str,
    is_pristine: bool,
    summary_rows,
    confirmation_rows,
    duplicate_rows,
) -> None:
    if getattr(workbook, "_external_links", ()):
        raise InvalidWorkbook("整改工作簿不接受外部链接。", original_value=filename)
    for rows, sheet_name in (
        (summary_rows, SUMMARY_SHEET),
        (confirmation_rows, CONFIRMATION_SHEET),
        (duplicate_rows, DUPLICATE_SHEET),
    ):
        for row_index, row in enumerate(rows):
            for column_index, cell in enumerate(row):
                if sheet_name == CONFIRMATION_SHEET and column_index >= len(CONFIRMATION_HEADERS):
                    if _contains_value(cell):
                        raise InvalidWorkbook(
                            f"{sheet_name}!{cell.coordinate} 超出资产确认表的列范围。",
                            original_value=filename,
                        )
                    continue
                # Report bad approval cells alongside other row issues.
                if (
                    sheet_name == CONFIRMATION_SHEET and not is_pristine
                    and row_index > 0 and column_index >= _APPROVAL_START
                ):
                    continue
                if cell.data_type in {"f", "e"}:
                    raise InvalidWorkbook(
                        f"{sheet_name}!{cell.coordinate} 不接受公式或 Excel 错误值。",
                        original_value=filename,
                    )
    if is_pristine:
        for row in confirmation_rows[1:]:
            if any(_contains_value(cell) for cell in row[_APPROVAL_START:]):
                raise InvalidWorkbook(
                    "原始整改表的批准字段和审核备注必须为空。",
                    original_value=filename,
                )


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

        try:
            pristine_summary = _stored_rows(pristine[SUMMARY_SHEET])
            reviewed_summary = _stored_rows(reviewed[SUMMARY_SHEET])
            pristine_confirmation = _stored_rows(pristine[CONFIRMATION_SHEET])
            reviewed_confirmation = _stored_rows(reviewed[CONFIRMATION_SHEET])
            pristine_duplicates = _stored_rows(pristine[DUPLICATE_SHEET])
            reviewed_duplicates = _stored_rows(reviewed[DUPLICATE_SHEET])
        except Exception as exc:
            raise InvalidWorkbook(
                "无法读取整改工作簿工作表，请检查文件内容。",
                original_value=pristine_filename if "pristine" in locals() else reviewed_filename,
            ) from exc
        _validate_workbook_role(
            pristine,
            filename=pristine_filename,
            is_pristine=True,
            summary_rows=pristine_summary,
            confirmation_rows=pristine_confirmation,
            duplicate_rows=pristine_duplicates,
        )
        _validate_workbook_role(
            reviewed,
            filename=reviewed_filename,
            is_pristine=False,
            summary_rows=reviewed_summary,
            confirmation_rows=reviewed_confirmation,
            duplicate_rows=reviewed_duplicates,
        )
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
        approval_rows = tuple(
            _approval_from_row(
                _row_number(row, fallback_row_number),
                dict(zip(headers, row)),
            )
            for fallback_row_number, row in enumerate(reviewed_confirmation[1:], start=2)
        )
        approvals = tuple(approval for approval, _issues in approval_rows)
        projection_issues = [
            issue
            for _approval, row_issues in approval_rows
            for issue in row_issues
        ]
        duplicate_column_count = max(
            [len(DUPLICATE_HEADERS)]
            + [len(row) for row in pristine_duplicates]
            + [len(row) for row in reviewed_duplicates]
        )
        evidence_issues = [
            *_compare_evidence(
                pristine_confirmation,
                reviewed_confirmation,
                sheet_name=CONFIRMATION_SHEET,
                headers=CONFIRMATION_HEADERS[:_APPROVAL_START],
                column_count=_APPROVAL_START,
            ),
            *_compare_evidence(
                pristine_duplicates,
                reviewed_duplicates,
                sheet_name=DUPLICATE_SHEET,
                headers=DUPLICATE_HEADERS,
                column_count=duplicate_column_count,
            ),
        ]
        cell_issues, invalid_cells = _approval_cell_issues(reviewed_confirmation)
        approval_issues, accepted_exceptions = _approval_issues(approvals, invalid_cells)
        issues = tuple(
            evidence_issues + cell_issues + projection_issues + approval_issues
        )
        criticality_counts = tuple(
            (criticality, sum(approval.criticality == criticality for approval in approvals))
            for criticality in ("A", "B", "C")
        )
        return ReviewedAssetPreflight(
            pristine_sha256=hashlib.sha256(pristine_content).hexdigest(),
            reviewed_sha256=hashlib.sha256(reviewed_content).hexdigest(),
            approvals=approvals,
            issues=issues,
            accepted_exceptions=tuple(accepted_exceptions),
            source_row_count=max(0, len(pristine_confirmation) - 1),
            duplicate_group_count=sum(
                len(row) > 3 and _text(row[3].value) == "是"
                for row in pristine_confirmation[1:]
            ),
            criticality_counts=criticality_counts,
            blank_parent_count=sum(not approval.parent_asset_code for approval in approvals),
            blank_serial_count=len(accepted_exceptions),
        )
    finally:
        pristine.close()
        reviewed.close()
