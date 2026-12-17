from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from itertools import chain
from typing import BinaryIO

from apps.common.workbooks import WorkbookReadError, open_xlsx_workbook


class ChecklistCadence(StrEnum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    OTHER = "other"


class ChecklistResponsible(StrEnum):
    OPERATOR = "operator"
    MAINTENANCE = "maintenance"


HEADER_SCAN_LIMIT = 25
REQUIRED_HEADERS = ("Task ID", "Task Description\nCN", "Responsible")
SHEET_CADENCES = (
    ("Checklist - Daily", ChecklistCadence.DAILY),
    ("Checklist - Weekly", ChecklistCadence.WEEKLY),
    ("Checklist - Monthly", ChecklistCadence.MONTHLY),
    ("Checklist - Other", ChecklistCadence.OTHER),
)
SHEET_ORDER = tuple(name for name, _ in SHEET_CADENCES)
ISSUE_FIELD_ORDER = ("catalog", "sheet", "header", *REQUIRED_HEADERS)


@dataclass(frozen=True)
class ChecklistCatalogItem:
    sheet_name: str
    source_row_number: int
    cadence: ChecklistCadence
    task_id: str
    description_cn: str
    responsible: ChecklistResponsible


@dataclass(frozen=True)
class ChecklistCatalogIssue:
    sheet_name: str | None
    row_number: int | None
    field_name: str
    original_value: str
    reason: str


@dataclass(frozen=True)
class ChecklistCatalogPreflight:
    candidates: tuple[ChecklistCatalogItem, ...]
    items: tuple[ChecklistCatalogItem, ...]
    issues: tuple[ChecklistCatalogIssue, ...]
    discovered_sheet_names: tuple[str, ...]
    missing_sheet_names: tuple[str, ...]

    @property
    def candidate_count(self) -> int:
        return len(self.candidates)

    @property
    def item_count(self) -> int:
        return len(self.items)

    @property
    def cadence_counts(self) -> dict[ChecklistCadence, int]:
        counts = dict.fromkeys(ChecklistCadence, 0)
        for item in self.items:
            counts[item.cadence] += 1
        return counts

    @property
    def operator_count(self) -> int:
        return sum(item.responsible == ChecklistResponsible.OPERATOR for item in self.items)

    @property
    def maintenance_count(self) -> int:
        return sum(item.responsible == ChecklistResponsible.MAINTENANCE for item in self.items)

    @property
    def is_valid(self) -> bool:
        return not self.issues and not self.missing_sheet_names


def task_key(task_id: str) -> str:
    return task_id.strip().casefold()


def _static_text(cell) -> str:
    if cell is not None and isinstance(cell.value, str) and cell.data_type not in ("f", "e"):
        return cell.value.strip()
    return ""


def _is_blank(cell) -> bool:
    if cell is None or cell.value is None:
        return True
    return isinstance(cell.value, str) and not cell.value.strip() and cell.data_type != "f"


def _field_issue(cell, header: str) -> tuple[str, str] | None:
    if _is_blank(cell):
        value = "" if cell is None or cell.value is None else cell.value
        return value, "必填字段为空。"
    if cell.data_type == "f":
        # Array formulas carry their source text on an object in openpyxl.
        source = cell.value if isinstance(cell.value, str) else getattr(cell.value, "text", None)
        return source or "", "目录字段不能使用公式。"
    text = _static_text(cell)
    if not text:
        return str(cell.value), "目录字段必须是静态文本。"
    if header == "Responsible" and text.casefold() not in ChecklistResponsible:
        return cell.value, "未知责任类型。"
    return None


def _find_header(sheet_name, leading_rows, issues):
    complete = []
    partial = None
    active_ranges = []
    for row_number, row, new_ranges in leading_rows:
        active_ranges = [bounds for bounds in active_ranges if bounds.max_row >= row_number]
        active_ranges.extend(bounds for bounds, _ in new_ranges)
        columns = {}
        for column, cell in row.items():
            header = _static_text(cell)
            if header in REQUIRED_HEADERS and not any(
                bounds.min_col <= column <= bounds.max_col for bounds in active_ranges
            ):
                columns.setdefault(header, []).append(column)
        if len(columns) == len(REQUIRED_HEADERS):
            complete.append((row_number, columns))
        elif columns and (partial is None or len(columns) > len(partial[1])):
            partial = (row_number, columns)

    if not complete and partial is None:
        issues.append(ChecklistCatalogIssue(sheet_name, None, "header", "", "未找到目录表头。"))
        return None
    if len(complete) > 1:
        for row_number, _ in complete[1:]:
            issues.append(ChecklistCatalogIssue(sheet_name, row_number, "header", "", "目录表头重复。"))
        return None

    row_number, columns = complete[0] if complete else partial
    valid = True
    for header in REQUIRED_HEADERS:
        locations = columns.get(header, [])
        if len(locations) != 1:
            reason = "缺少表头。" if not locations else "表头重复。"
            issues.append(
                ChecklistCatalogIssue(sheet_name, row_number, header, header if locations else "", reason)
            )
            valid = False
    if valid:
        return row_number, tuple(columns[h][0] for h in REQUIRED_HEADERS)
    return None


def _stored_rows(sheet):
    # The read-only iter_rows() API pads gaps. Use the same openpyxl decoder
    # as ReadOnlyWorksheet, before its row/column padding step.
    from openpyxl.cell.read_only import ReadOnlyCell
    from openpyxl.worksheet._reader import WorkSheetParser

    book = sheet.parent
    with sheet._get_source() as source:
        parser = WorkSheetParser(source, sheet._shared_strings, data_only=book.data_only,
                                 epoch=book.epoch, date_formats=book._date_formats,
                                 timedelta_formats=book._timedelta_formats)
        for number, cells in parser.parse():
            if cells:
                yield number, {c["column"]: ReadOnlyCell(sheet, **c) for c in cells}


def _worksheet_rows(sheet, filename: str):
    # The read-only workbook defers worksheet XML decoding to iteration.
    try:
        from openpyxl.worksheet.cell_range import CellRange

        # Producers can understate the dimensions. Consume the actual sheet XML.
        sheet.reset_dimensions()
        for row_number, row in _stored_rows(sheet):
            ranges = []
            for cell in row.values():
                # Only an array's anchor carries a formula tag. Other cells in its
                # rectangle can look like ordinary strings even with data_only=False.
                ref = getattr(cell.value, "ref", None) if cell.data_type == "f" else None
                if ref is not None:
                    bounds = CellRange(ref)
                    if bounds.title or (bounds.min_row, bounds.min_col) != (row_number, cell.column):
                        raise ValueError("Invalid worksheet formula range")
                    ranges.append((bounds, cell))
            yield row_number, row, tuple(ranges)
    except Exception as exc:
        raise WorkbookReadError("无法读取工作簿，请检查文件格式或内容。", original_value=filename) from exc


def _sheet_candidates(
    sheet, cadence: ChecklistCadence, issues: list[ChecklistCatalogIssue], filename: str,
) -> Iterator[tuple[ChecklistCatalogItem, str]]:
    rows = _worksheet_rows(sheet, filename)
    leading_rows = []
    for entry in rows:
        if entry[0] > HEADER_SCAN_LIMIT:
            rows = chain((entry,), rows)
            break
        leading_rows.append(entry)
    header = _find_header(sheet.title, leading_rows, issues)
    if header is None:
        return

    header_row, catalog_columns = header
    # After header discovery only three columns need range membership. Track
    # their furthest covered row without walking any rectangle or missing row.
    coverage = {}
    for row_number, row, new_ranges in chain(leading_rows, rows):
        for bounds, anchor in new_ranges:
            for column in catalog_columns:
                if bounds.min_col <= column <= bounds.max_col:
                    if column not in coverage or coverage[column][0] < bounds.max_row:
                        coverage[column] = (bounds.max_row, anchor)
        if row_number <= header_row:
            continue
        cells = tuple(row.get(column) for column in catalog_columns)
        if all(_is_blank(cell) for cell in cells):
            continue
        # An adjacent array template can store only its anchor. Check the
        # formula coverage of all three positions even when caches are absent.
        covered_cells = tuple(
            coverage[column][1] if column in coverage and row_number <= coverage[column][0] else cell
            for column, cell in zip(catalog_columns, cells, strict=True)
        )
        if row_number == header_row + 1 and all(
            cell is not None and cell.data_type == "f" for cell in covered_cells
        ):
            continue

        valid = True
        for field_name, cell, covered in zip(REQUIRED_HEADERS, cells, covered_cells, strict=True):
            issue = _field_issue(covered if cell is not None else None, field_name)
            if issue is not None:
                issues.append(ChecklistCatalogIssue(sheet.title, row_number, field_name, *issue))
                valid = False
        if not valid:
            continue

        task_id, description_cn, responsible_text = (_static_text(cell) for cell in cells)
        item = ChecklistCatalogItem(
            sheet_name=sheet.title,
            source_row_number=row_number,
            cadence=cadence,
            task_id=task_id,
            description_cn=description_cn,
            responsible=ChecklistResponsible(responsible_text.casefold()),
        )
        yield item, cells[0].value


def _issue_order(issue: ChecklistCatalogIssue) -> tuple[int, int, int]:
    return (
        SHEET_ORDER.index(issue.sheet_name) if issue.sheet_name is not None else -1,
        issue.row_number or 0,
        ISSUE_FIELD_ORDER.index(issue.field_name),
    )


def preflight_checklist_catalog(
    uploaded_file: BinaryIO, *, filename: str
) -> ChecklistCatalogPreflight:
    """Read the static checklist catalog from the four named worksheets."""
    workbook = open_xlsx_workbook(uploaded_file, filename=filename)
    try:
        worksheets = {sheet.title: sheet for sheet in workbook.worksheets}
        discovered_sheet_names = []
        missing_sheet_names = []
        sources = []
        issues = []
        for sheet_name, cadence in SHEET_CADENCES:
            if sheet_name not in worksheets:
                missing_sheet_names.append(sheet_name)
                issues.append(ChecklistCatalogIssue(sheet_name, None, "sheet", sheet_name, "缺少工作表。"))
                continue
            discovered_sheet_names.append(sheet_name)
            sheet_sources = list(_sheet_candidates(worksheets[sheet_name], cadence, issues, filename))
            if not sheet_sources:
                issues.append(ChecklistCatalogIssue(sheet_name, None, "catalog", "", "检查表没有静态目录项。"))
            sources.extend(sheet_sources)

        counts = Counter(task_key(item.task_id) for item, _ in sources)
        items = []
        for item, original_id in sources:
            if counts[task_key(item.task_id)] > 1:
                issues.append(
                    ChecklistCatalogIssue(item.sheet_name, item.source_row_number,
                                          "Task ID", original_id, "Task ID 重复。")
                )
            else:
                items.append(item)
        return ChecklistCatalogPreflight(
            candidates=tuple(item for item, _ in sources),
            items=tuple(items),
            issues=tuple(sorted(issues, key=_issue_order)),
            discovered_sheet_names=tuple(discovered_sheet_names),
            missing_sheet_names=tuple(missing_sheet_names),
        )
    finally:
        workbook.close()
