import io
import re
from typing import BinaryIO

from apps.assets.services.imports import (
    SOURCE_ASSET_HEADERS,
    InvalidWorkbook,
    SourceAssetCandidate,
    SourceAssetPreflight,
    preflight_source_asset_workbook,
)

SUMMARY_SHEET = "说明与摘要"
CONFIRMATION_SHEET = "资产确认"
DUPLICATE_SHEET = "重复冲突明细"
APPROVAL_HEADERS = (
    "批准_Asset ID",
    "批准_父资产 ID",
    "批准_设备名称",
    "批准_型号",
    "批准_制造商",
    "批准_序列号",
    "批准_投用日期",
    "批准_关键度",
    "批准_个人责任人",
    "批准_位置",
    "批准_描述",
    "批准_型号标记",
    "批准_生产线",
    "批准_工序",
    "审核备注",
)
_SOURCE_FIELDS = (
    ("asset_id", "Asset ID"),
    ("parent_asset_id", "父资产 ID"),
    ("asset_name", "设备名称"),
    ("asset_model", "型号"),
    ("manufacturer", "制造商"),
    ("serial_number", "序列号"),
    ("commissioning_date", "投用日期"),
    ("criticality", "关键度"),
    ("department_owner", "部门/责任人"),
    ("physical_location", "位置"),
    ("asset_description", "描述"),
    ("asset_model_mark", "型号标记"),
)
CONFIRMATION_HEADERS = (
    "规范化 ID", "源行号", "源 Asset ID", "是否重复", "冲突字段",
    *(f"源候选_{label}" for _, label in _SOURCE_FIELDS[1:]),
    *APPROVAL_HEADERS,
)
DUPLICATE_HEADERS = ("规范化 ID", "源行号", "冲突字段", *SOURCE_ASSET_HEADERS)
_ILLEGAL_XML = re.compile(
    "[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]"
)


def _safe_value(value):
    if not isinstance(value, str):
        return value
    value = _ILLEGAL_XML.sub("�", value)
    if value.lstrip().startswith(("=", "+", "-", "@")):
        value = "'" + value
    return value


def _candidate_values(rows: list[SourceAssetCandidate], field: str) -> list[str]:
    values = []
    seen = set()
    for row in rows:
        value = getattr(row, field)
        rendered = "" if value is None else str(value)
        if rendered.strip() and rendered not in seen:
            seen.add(rendered)
            values.append(rendered)
    return values


def _joined_values(values) -> str:
    return "\n".join(_safe_value(str(value)) for value in values)


def _append_row(sheet, values):
    from openpyxl.cell import Cell

    values = tuple(values)
    if any(isinstance(value, str) and len(value) > 32_767 for value in values):
        raise InvalidWorkbook(
            "整改工作簿单元格文本超过 Excel 32,767 字符上限，无法完整保留源值。"
        )
    # openpyxl otherwise infers an Excel error for literal text such as "#N/A".
    cells = []
    for value in values:
        if isinstance(value, str):
            cell = Cell(sheet, value=value)
            cell.data_type = "s"
            cells.append(cell)
        else:
            cells.append(value)
    sheet.append(cells)


def _summary_rows(preflight: SourceAssetPreflight, filename: str):
    return (
        ("源文件名", _safe_value(filename)),
        ("源数据行数", preflight.source_row_count),
        ("占位行", _joined_values(preflight.placeholder_row_numbers)),
        ("候选行数", preflight.candidate_row_count),
        ("唯一资产数", preflight.distinct_asset_count),
        ("重复组数", preflight.duplicate_group_count),
        ("额外重复行数", preflight.extra_duplicate_row_count),
        ("空关键度数", preflight.missing_criticality_count),
        ("责任人待确认数", preflight.owner_review_count),
        ("源责任部门值", _joined_values(preflight.owner_values)),
        ("填写说明", "所有批准_列及审核备注留待授权业务人员填写；源候选值并非批准值。"),
        ("审核说明", "重复源行属于同一资产的冲突记录，不自动选定规范值；部门代码不可视为个人责任人。"),
        ("用途", "本工作簿仅收集业务确认，不执行导入；填写后仍需单独批准受控转换或导入。"),
    )


def build_source_asset_remediation_workbook(
    uploaded_file: BinaryIO,
    *,
    filename: str,
) -> bytes:
    preflight = preflight_source_asset_workbook(uploaded_file, filename=filename)
    missing_headers = [
        header for header in SOURCE_ASSET_HEADERS if header not in preflight.available_headers
    ]
    if missing_headers:
        raise InvalidWorkbook(
            f"整改工作簿缺少必需源表头：{', '.join(missing_headers)}。",
            original_value=filename,
        )

    from openpyxl import Workbook
    from openpyxl.styles import Alignment

    rows_by_id: dict[str, list[SourceAssetCandidate]] = {}
    unresolved = []
    for candidate in preflight.candidates:
        if candidate.asset_id_key:
            rows_by_id.setdefault(candidate.asset_id_key, []).append(candidate)
        else:
            unresolved.append([candidate])
    groups = [rows_by_id[key] for key in sorted(rows_by_id)] + unresolved

    workbook = Workbook()
    try:
        summary = workbook.active
        summary.title = SUMMARY_SHEET
        for row in _summary_rows(preflight, filename):
            _append_row(summary, row)
        confirmation = workbook.create_sheet(CONFIRMATION_SHEET)
        _append_row(confirmation, CONFIRMATION_HEADERS)
        detail = workbook.create_sheet(DUPLICATE_SHEET)
        _append_row(detail, DUPLICATE_HEADERS)

        for rows in groups:
            rows = sorted(rows, key=lambda row: row.row_number)
            key = rows[0].asset_id_key or f"缺少 ID（源行 {rows[0].row_number}）"
            values = [_candidate_values(rows, field) for field, _ in _SOURCE_FIELDS]
            conflicts = "\n".join(
                header for header, candidates in zip(SOURCE_ASSET_HEADERS, values)
                if len(candidates) > 1
            )
            is_duplicate = bool(rows[0].asset_id_key and len(rows) > 1)
            _append_row(confirmation, (
                _safe_value(key),
                _joined_values(row.row_number for row in rows),
                _joined_values(values[0]),
                "是" if is_duplicate else "否",
                conflicts,
                *(_joined_values(candidates) for candidates in values[1:]),
                *(None for _ in APPROVAL_HEADERS),
            ))
            if is_duplicate:
                for row in rows:
                    _append_row(detail, (
                        _safe_value(key), row.row_number, conflicts,
                        *(_safe_value(getattr(row, field)) for field, _ in _SOURCE_FIELDS),
                    ))

        for sheet in (confirmation, detail):
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            for row in sheet.iter_rows(min_row=2):
                for cell in row:
                    cell.alignment = Alignment(wrap_text=True, vertical="top")
        for row in summary:
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, vertical="top")

        buffer = io.BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()
    finally:
        workbook.close()
