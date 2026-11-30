import csv
import io
import logging
import math
import re
import zipfile
from dataclasses import dataclass
from pathlib import PurePath
from typing import BinaryIO

from django.db import IntegrityError, transaction

from apps.assets.models import (
    Asset,
    AssetImportBatch,
    AssetImportIssue,
    normalize_asset_code,
)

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


@dataclass(frozen=True)
class ImportIssue:
    row_number: int | None
    field_name: str
    original_value: str
    reason: str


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


def _read_workbook(uploaded_file: BinaryIO, filename: str):
    if PurePath(filename).suffix.casefold() != ".xlsx":
        raise InvalidWorkbook("只支持 .xlsx 格式的工作簿。", original_value=filename)

    uploaded_file.seek(0)
    try:
        with zipfile.ZipFile(uploaded_file) as archive:
            names = {name.replace("\\", "/").casefold() for name in archive.namelist()}
            has_vba_part = "xl/vbaproject.bin" in names
            content_types_name = next(
                (name for name in archive.namelist() if name.casefold() == "[content_types].xml"),
                None,
            )
            has_macro_content_type = False
            if content_types_name is not None:
                from defusedxml import ElementTree

                content_types = ElementTree.fromstring(archive.read(content_types_name))
                has_macro_content_type = any(
                    "vbaproject" in element.attrib.get("ContentType", "").casefold()
                    or "macroenabled" in element.attrib.get("ContentType", "").casefold()
                    for element in content_types
                )
    except (OSError, zipfile.BadZipFile, zipfile.LargeZipFile) as exc:
        raise InvalidWorkbook("无法打开工作簿，请检查文件格式。", original_value=filename) from exc

    if has_vba_part or has_macro_content_type:
        raise InvalidWorkbook("不接受包含宏的工作簿。", original_value=filename)

    uploaded_file.seek(0)
    try:
        from openpyxl import load_workbook
        from openpyxl.xml import DEFUSEDXML
    except ImportError as exc:
        raise InvalidWorkbook("XLSX 导入依赖未安装，请启用 equipment-register 可选依赖。") from exc

    if not DEFUSEDXML:
        raise InvalidWorkbook("XML 安全解析组件未启用，无法处理工作簿。")

    try:
        return load_workbook(uploaded_file, read_only=True, data_only=False)
    except Exception as exc:
        raise InvalidWorkbook("无法读取工作簿，请检查文件格式或内容。", original_value=filename) from exc


def _parse_year(value) -> int | None:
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


def _parse_sheet(workbook) -> tuple[list[dict], list[ImportIssue]]:
    if not workbook.worksheets:
        return [], [_issue(None, "file", "", "工作簿中没有工作表。")]

    sheet = workbook.worksheets[0]
    sheet.reset_dimensions()
    header_row = next(sheet.iter_rows(min_row=1, max_row=1), None)
    if not header_row or all(_is_blank(cell.value) for cell in header_row):
        return [], [_issue(1, "header", "", "首个工作表缺少表头。")]

    issues: list[ImportIssue] = []
    columns: dict[str, int] = {}
    for column_index, cell in enumerate(header_row):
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
        year = _parse_year(raw_year)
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
