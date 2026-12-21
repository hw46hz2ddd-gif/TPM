import csv
import io
import logging
import math
import re
from contextlib import closing
from dataclasses import dataclass
from typing import BinaryIO

from django.db import IntegrityError, transaction

from apps.assets.models import (
    Asset,
    AssetImportBatch,
    AssetImportIssue,
    normalize_asset_code,
)
from apps.assets.services.preview_format import is_review_preview
from apps.common.workbooks import WorkbookReadError, open_xlsx_workbook

logger = logging.getLogger(__name__)
MAX_POSTGRES_INTEGER = 2_147_483_647

CHINESE_HEADERS = {
    "asset_code": "设备编号",
    "name": "设备名称",
    "model": "型号",
    "location": "位置",
    "commissioning_year": "投用年份",
    "owner_name": "设备责任人",
    "production_line": "所属产线",
    "process": "所属工序",
    "manufacturer": "制造商",
}
ENGLISH_HEADERS = {
    "asset_code": "asset_code",
    "name": "name",
    "model": "model",
    "location": "location",
    "commissioning_year": "commissioning_year",
    "owner_name": "owner_name",
    "production_line": "production_line",
    "process": "process",
    "manufacturer": "manufacturer",
}
HEADER_TO_FIELD = {
    **{header: field for field, header in CHINESE_HEADERS.items()},
    **{header: field for field, header in ENGLISH_HEADERS.items()},
}
REQUIRED_FIELDS = (
    "asset_code",
    "name",
    "model",
    "location",
    "commissioning_year",
    "owner_name",
)
TEXT_FIELDS = (
    "asset_code",
    "name",
    "model",
    "location",
    "owner_name",
    "production_line",
    "process",
    "manufacturer",
)
FIELD_LABELS = {
    **CHINESE_HEADERS,
    "header": "表头",
    "file": "文件",
}
SOURCE_ASSET_HEADERS: tuple[str, ...] = (
    "Asset ID",
    "Parent Asset ID",
    "Asset Name",
    "Asset Model",
    "Manufacturer",
    "Serial Number",
    "Commissioning Date",
    "Criticality",
    "Department/Owner",
    "Physical Location",
    "Asset Description",
    "Asset Model Mark",
)


@dataclass(frozen=True)
class ImportIssue:
    row_number: int | None
    field_name: str
    original_value: str
    reason: str


@dataclass(frozen=True)
class SourceAssetPreflightIssue:
    row_number: int
    asset_id: str
    field_name: str
    original_value: str
    reason: str


@dataclass(frozen=True)
class SourceAssetCandidate:
    row_number: int
    asset_id: str
    asset_id_key: str
    parent_asset_id: object
    asset_name: object
    asset_model: object
    manufacturer: object
    serial_number: object
    commissioning_date: object
    criticality: object
    department_owner: object
    physical_location: object
    asset_description: object
    asset_model_mark: object


@dataclass(frozen=True)
class SourceAssetPreflight:
    source_row_count: int
    placeholder_row_numbers: tuple[int, ...]
    candidate_row_count: int
    distinct_asset_count: int
    duplicate_group_count: int
    extra_duplicate_row_count: int
    missing_criticality_count: int
    owner_review_count: int
    owner_values: tuple[str, ...]
    issues: tuple[SourceAssetPreflightIssue, ...]
    available_headers: tuple[str, ...]
    candidates: tuple[SourceAssetCandidate, ...]


class InvalidWorkbook(ValueError):
    def __init__(self, reason: str, *, original_value: str = ""):
        super().__init__(reason)
        self.issue = ImportIssue(None, "file", original_value, reason)


def _issue(
    row_number: int | None,
    field_name: str,
    original_value,
    reason: str,
) -> ImportIssue:
    return ImportIssue(
        row_number=row_number,
        field_name=field_name,
        original_value="" if original_value is None else str(original_value),
        reason=reason,
    )


def _is_blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _cell_at(row, column_index):
    return row[column_index] if column_index < len(row) else None


def _source_cell_value(row, column_index: int | None) -> object:
    cell = _cell_at(row, column_index) if column_index is not None else None
    return cell.value if cell is not None else None


def _read_workbook(uploaded_file: BinaryIO, filename: str, *, data_only: bool = False):
    try:
        return open_xlsx_workbook(uploaded_file, filename=filename, data_only=data_only)
    except WorkbookReadError as exc:
        raise InvalidWorkbook(exc.reason, original_value=exc.original_value) from exc


def _check_source_cell(cell, formula_cells: set[str]) -> None:
    if cell.data_type == "e":
        raise InvalidWorkbook(
            f"MD_Equipment!{cell.coordinate} 包含 Excel 错误值，请修正后重试。",
            original_value=str(cell.value),
        )
    if cell.data_type == "f":
        formula_cells.add(cell.coordinate)


def parse_commissioning_year(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        year = value
    elif isinstance(value, float) and math.isfinite(value) and value.is_integer():
        year = int(value)
    elif isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value.strip()):
        year = int(value.strip())
    else:
        return None
    return year if 0 < year <= MAX_POSTGRES_INTEGER else None


def preflight_source_asset_workbook(
    uploaded_file: BinaryIO,
    *,
    filename: str,
) -> SourceAssetPreflight:
    workbook = _read_workbook(uploaded_file, filename)
    try:
        if "MD_Equipment" not in workbook.sheetnames:
            raise InvalidWorkbook("源工作簿缺少 MD_Equipment 工作表。", original_value=filename)

        sheet = workbook["MD_Equipment"]
        sheet.reset_dimensions()
        header_row = next(sheet.iter_rows(min_row=1, max_row=1), None)
        if not header_row:
            raise InvalidWorkbook("MD_Equipment 工作表缺少表头。", original_value=filename)

        columns: dict[str, int] = {}
        formula_cells: set[str] = set()
        required_headers = ("Asset ID", "Criticality", "Department/Owner")
        for column_index, cell in enumerate(header_row):
            _check_source_cell(cell, formula_cells)
            if _is_blank(cell.value):
                continue
            header = str(cell.value).strip()
            if header in columns:
                raise InvalidWorkbook(f"MD_Equipment 表头重复：{header}。", original_value=header)
            columns[header] = column_index
        missing_headers = [header for header in required_headers if header not in columns]
        if missing_headers:
            raise InvalidWorkbook(
                f"MD_Equipment 缺少必需表头：{', '.join(missing_headers)}。",
                original_value=filename,
            )

        source_row_count = 0
        placeholder_rows: list[int] = []
        candidates: list[SourceAssetCandidate] = []
        owner_values: set[str] = set()
        for row_number, row in enumerate(sheet.iter_rows(min_row=2), start=2):
            if all(_is_blank(cell.value) for cell in row):
                continue
            for field in SOURCE_ASSET_HEADERS:
                if field in columns:
                    cell = _cell_at(row, columns[field])
                    if cell is not None:
                        _check_source_cell(cell, formula_cells)
            source_row_count += 1
            asset_value = _source_cell_value(row, columns["Asset ID"])
            owner_value = _source_cell_value(row, columns["Department/Owner"])
            asset_id = "" if asset_value is None else str(asset_value).strip()
            asset_id_key = normalize_asset_code(asset_id)
            owner = "" if owner_value is None else str(owner_value).strip()

            if asset_id_key == "xxxxxxx" and owner.casefold() == "dummy":
                placeholder_rows.append(row_number)
                continue
            if owner:
                owner_values.add(owner)
            candidates.append(
                SourceAssetCandidate(
                    row_number=row_number,
                    asset_id=asset_id,
                    asset_id_key=asset_id_key,
                    parent_asset_id=_source_cell_value(row, columns.get("Parent Asset ID")),
                    asset_name=_source_cell_value(row, columns.get("Asset Name")),
                    asset_model=_source_cell_value(row, columns.get("Asset Model")),
                    manufacturer=_source_cell_value(row, columns.get("Manufacturer")),
                    serial_number=_source_cell_value(row, columns.get("Serial Number")),
                    commissioning_date=_source_cell_value(row, columns.get("Commissioning Date")),
                    criticality=_source_cell_value(row, columns["Criticality"]),
                    department_owner=owner_value,
                    physical_location=_source_cell_value(row, columns.get("Physical Location")),
                    asset_description=_source_cell_value(row, columns.get("Asset Description")),
                    asset_model_mark=_source_cell_value(row, columns.get("Asset Model Mark")),
                )
            )

        # The formula-visible view hides cached Excel errors. Never use cached
        # results as source evidence or evaluate the formulas ourselves.
        if formula_cells:
            with closing(_read_workbook(uploaded_file, filename, data_only=True)) as cached:
                cached_sheet = cached["MD_Equipment"]
                cached_sheet.reset_dimensions()
                for row in cached_sheet.iter_rows():
                    for cell in row:
                        if cell.data_type == "e" and cell.coordinate in formula_cells:
                            _check_source_cell(cell, formula_cells)

        rows_by_asset_id: dict[str, list[SourceAssetCandidate]] = {}
        for candidate in candidates:
            if candidate.asset_id_key:
                rows_by_asset_id.setdefault(candidate.asset_id_key, []).append(candidate)
        duplicate_groups = {
            asset_id_key: rows
            for asset_id_key, rows in rows_by_asset_id.items()
            if len(rows) > 1
        }

        issues: list[SourceAssetPreflightIssue] = []
        missing_criticality_count = 0
        for candidate in candidates:
            if candidate.asset_id_key in duplicate_groups:
                issues.append(
                    SourceAssetPreflightIssue(
                        row_number=candidate.row_number,
                        asset_id=candidate.asset_id,
                        field_name="asset_id",
                        original_value=candidate.asset_id,
                        reason="同一规范化 Asset ID 在源工作簿中出现多次；不得自动选择规范值。",
                    )
                )
            if _is_blank(candidate.criticality):
                missing_criticality_count += 1
                issues.append(
                    SourceAssetPreflightIssue(
                        row_number=candidate.row_number,
                        asset_id=candidate.asset_id,
                        field_name="criticality",
                        original_value="",
                        reason="关键度为空；需要业务确认。",
                    )
                )
            owner_value = candidate.department_owner
            issues.append(
                SourceAssetPreflightIssue(
                    row_number=candidate.row_number,
                    asset_id=candidate.asset_id,
                    field_name="department_owner",
                    original_value="" if owner_value is None else str(owner_value),
                    reason="Department/Owner 尚未映射为经批准的个人责任人；需要人工确认。",
                )
            )

        field_order = {"asset_id": 0, "criticality": 1, "department_owner": 2}
        issues.sort(key=lambda issue: (issue.row_number, field_order[issue.field_name]))
        return SourceAssetPreflight(
            source_row_count=source_row_count,
            placeholder_row_numbers=tuple(placeholder_rows),
            candidate_row_count=len(candidates),
            distinct_asset_count=len(rows_by_asset_id),
            duplicate_group_count=len(duplicate_groups),
            extra_duplicate_row_count=sum(len(rows) - 1 for rows in duplicate_groups.values()),
            missing_criticality_count=missing_criticality_count,
            owner_review_count=len(candidates),
            owner_values=tuple(sorted(owner_values)),
            issues=tuple(issues),
            available_headers=tuple(columns),
            candidates=tuple(candidates),
        )
    finally:
        workbook.close()


def _parse_sheet(workbook) -> tuple[list[dict], list[ImportIssue]]:
    if not workbook.worksheets:
        return [], [_issue(None, "file", "", "工作簿中没有工作表。")]
    if is_review_preview(workbook):
        return [], [_issue(
            None, "file", workbook.worksheets[0].title,
            "审核预览仅供核对。请使用原始整改表和审核表走受控导入流程。",
        )]

    sheet = workbook.worksheets[0]
    sheet.reset_dimensions()
    header_row = next(sheet.iter_rows(min_row=1, max_row=1), None)
    if not header_row or all(_is_blank(cell.value) for cell in header_row):
        return [], [_issue(1, "header", "", "首个工作表缺少表头。")]

    issues: list[ImportIssue] = []
    columns: dict[str, int] = {}
    for column_index, cell in enumerate(header_row):
        if cell.data_type == "e":
            issues.append(_issue(
                1, "header", cell.value, f"{cell.coordinate} 包含 Excel 错误值，请修正后重新上传。"
            ))
            continue
        if cell.data_type == "f":
            issues.append(_issue(1, "header", cell.value, "表头不能使用公式。"))
            continue
        if _is_blank(cell.value):
            continue
        header = str(cell.value).strip()
        field_name = HEADER_TO_FIELD.get(header)
        if field_name is None:
            issues.append(_issue(1, "header", header, "无法识别此表头。"))
            continue
        if field_name in columns:
            issues.append(_issue(1, field_name, header, "同一字段不能重复出现。"))
            continue
        columns[field_name] = column_index

    for required_field in REQUIRED_FIELDS:
        if required_field not in columns:
            issues.append(
                _issue(1, required_field, "", f"缺少必需表头：{FIELD_LABELS[required_field]}。")
            )
    if issues:
        return [], issues

    candidates: list[dict] = []
    seen_codes: set[str] = set()
    for row_number, row in enumerate(sheet.iter_rows(min_row=2), start=2):
        if all(_is_blank(cell.value) for cell in row):
            continue

        row_issues: list[ImportIssue] = []
        for column_index, cell in enumerate(row):
            if column_index not in columns.values() and not _is_blank(cell.value):
                row_issues.append(
                    _issue(row_number, "header", cell.value, "数据所在列没有可识别的表头。")
                )
        for field_name, column_index in columns.items():
            cell = _cell_at(row, column_index)
            if cell is not None and cell.data_type == "f":
                row_issues.append(
                    _issue(row_number, field_name, cell.value, "不接受公式单元格，请填写静态值。")
                )
            elif cell is not None and cell.data_type == "e":
                row_issues.append(
                    _issue(row_number, field_name, cell.value, "请修正 Excel 错误值后重新上传。")
                )
        if row_issues:
            issues.extend(row_issues)
            continue

        values: dict = {}
        code_cell = _cell_at(row, columns["asset_code"])
        code_value = code_cell.value if code_cell is not None else None
        code = "" if code_value is None else str(code_value).strip()
        if not code:
            row_issues.append(_issue(row_number, "asset_code", code_value, "设备编号不能为空。"))
        elif len(code) > 255:
            row_issues.append(_issue(row_number, "asset_code", code_value, "设备编号不能超过 255 个字符。"))
        else:
            code_key = normalize_asset_code(code)
            if code_key in seen_codes:
                row_issues.append(_issue(row_number, "asset_code", code_value, "本工作簿中设备编号重复。"))
            else:
                seen_codes.add(code_key)
            values["asset_code"] = code
            values["asset_code_key"] = code_key

        for field_name in REQUIRED_FIELDS:
            if field_name in {"asset_code", "commissioning_year"}:
                continue
            cell = _cell_at(row, columns[field_name])
            raw_value = cell.value if cell is not None else None
            value = "" if raw_value is None else str(raw_value).strip()
            if not value:
                row_issues.append(
                    _issue(row_number, field_name, raw_value, f"{FIELD_LABELS[field_name]}不能为空。")
                )
            elif len(value) > 255:
                row_issues.append(
                    _issue(row_number, field_name, raw_value, f"{FIELD_LABELS[field_name]}不能超过 255 个字符。")
                )
            else:
                values[field_name] = value

        year_cell = _cell_at(row, columns["commissioning_year"])
        raw_year = year_cell.value if year_cell is not None else None
        year = parse_commissioning_year(raw_year)
        if year is None:
            row_issues.append(
                _issue(row_number, "commissioning_year", raw_year, "投用年份必须是有效的正整数。")
            )
        else:
            values["commissioning_year"] = year

        for field_name in TEXT_FIELDS:
            if field_name in REQUIRED_FIELDS:
                continue
            cell = _cell_at(row, columns[field_name]) if field_name in columns else None
            raw_value = cell.value if cell is not None else None
            value = "" if raw_value is None else str(raw_value).strip()
            if len(value) > 255:
                row_issues.append(
                    _issue(row_number, field_name, raw_value, f"{FIELD_LABELS[field_name]}不能超过 255 个字符。")
                )
            else:
                values[field_name] = value

        if row_issues:
            issues.extend(row_issues)
        else:
            values["_row_number"] = row_number
            candidates.append(values)

    if not candidates and not issues:
        issues.append(_issue(None, "file", "", "工作簿中没有可导入的数据行。"))
    return candidates, issues


def _save_failed_batch(batch: AssetImportBatch, issues: list[ImportIssue]) -> AssetImportBatch:
    AssetImportIssue.objects.bulk_create(
        [
            AssetImportIssue(
                batch=batch,
                row_number=issue.row_number,
                field_name=issue.field_name,
                original_value=issue.original_value,
                reason=issue.reason,
            )
            for issue in issues
        ]
    )
    batch.status = AssetImportBatch.Status.FAILED
    batch.imported_count = 0
    batch.issue_count = len(issues)
    batch.save(update_fields=("status", "imported_count", "issue_count"))
    return batch


def import_asset_workbook(uploaded_file: BinaryIO, *, filename: str) -> AssetImportBatch:
    batch = AssetImportBatch.objects.create(
        uploaded_filename=filename,
        status=AssetImportBatch.Status.PENDING,
    )

    try:
        workbook = _read_workbook(uploaded_file, filename)
        try:
            candidates, issues = _parse_sheet(workbook)
        finally:
            workbook.close()
    except InvalidWorkbook as exc:
        return _save_failed_batch(batch, [exc.issue])
    except Exception:
        logger.exception("Unable to parse asset workbook %r", filename)
        return _save_failed_batch(
            batch,
            [_issue(None, "file", filename, "无法读取工作簿，请检查文件格式或内容。")],
        )

    if candidates:
        candidate_keys = {candidate["asset_code_key"] for candidate in candidates}
        existing_keys = set(
            Asset.objects.filter(asset_code_key__in=candidate_keys).values_list(
                "asset_code_key", flat=True
            )
        )
        for candidate in candidates:
            if candidate["asset_code_key"] in existing_keys:
                issues.append(
                    _issue(
                        candidate["_row_number"],
                        "asset_code",
                        candidate["asset_code"],
                        "设备编号已存在，导入不会覆盖已有设备。",
                    )
                )
    if issues:
        return _save_failed_batch(batch, issues)

    try:
        with transaction.atomic():
            Asset.objects.bulk_create(
                [
                    Asset(
                        asset_code=candidate["asset_code"],
                        asset_code_key=candidate["asset_code_key"],
                        name=candidate["name"],
                        model=candidate["model"],
                        location=candidate["location"],
                        commissioning_year=candidate["commissioning_year"],
                        owner_name=candidate["owner_name"],
                        production_line=candidate["production_line"],
                        process=candidate["process"],
                        manufacturer=candidate["manufacturer"],
                    )
                    for candidate in candidates
                ]
            )
            batch.status = AssetImportBatch.Status.SUCCESS
            batch.imported_count = len(candidates)
            batch.issue_count = 0
            batch.save(update_fields=("status", "imported_count", "issue_count"))
    except IntegrityError:
        return _save_failed_batch(
            batch,
            [_issue(None, "asset_code", "", "提交时设备编号发生冲突，未导入任何设备；请重新上传。")],
        )

    return batch


def build_asset_template() -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "设备台账"
    worksheet.append(tuple(CHINESE_HEADERS.values()))
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = "A1:I1"
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def _safe_csv_value(value) -> str:
    text = "" if value is None else str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def build_import_report(batch: AssetImportBatch) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("行号", "字段", "原始值", "原因"))
    for issue in batch.issues.order_by("row_number", "id"):
        row_number = "" if issue.row_number is None else issue.row_number
        field_label = FIELD_LABELS.get(issue.field_name, issue.field_name)
        writer.writerow(
            tuple(
                _safe_csv_value(value)
                for value in (row_number, field_label, issue.original_value, issue.reason)
            )
        )
    return ("\ufeff" + output.getvalue()).encode("utf-8")
