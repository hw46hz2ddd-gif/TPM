from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from itertools import islice
from typing import BinaryIO

from apps.common.workbooks import open_xlsx_workbook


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


def _static_text(cell) -> str:
    if cell is not None and isinstance(cell.value, str) and cell.data_type not in ("f", "e"):
        return cell.value.strip()
    return ""


def _sheet_items(sheet, cadence: ChecklistCadence) -> Iterator[ChecklistCatalogItem]:
    rows = enumerate(sheet.iter_rows(), start=1)
    for header_row, row in islice(rows, HEADER_SCAN_LIMIT):
        columns = {}
        for column, cell in enumerate(row):
            header = _static_text(cell)
            if header in REQUIRED_HEADERS:
                columns[header] = column
        if len(columns) == len(REQUIRED_HEADERS):
            break
    else:
        return

    catalog_columns = tuple(columns[header] for header in REQUIRED_HEADERS)
    for row_number, row in rows:
        cells = tuple(row[column] if column < len(row) else None for column in catalog_columns)
        if row_number == header_row + 1 and all(cell is not None and cell.data_type == "f" for cell in cells):
            continue

        task_id, description_cn, responsible_text = (_static_text(cell) for cell in cells)
        if not task_id or not description_cn:
            continue
        try:
            responsible = ChecklistResponsible(responsible_text.casefold())
        except ValueError:
            continue

        yield ChecklistCatalogItem(
            sheet_name=sheet.title,
            source_row_number=row_number,
            cadence=cadence,
            task_id=task_id,
            description_cn=description_cn,
            responsible=responsible,
        )


def preflight_checklist_catalog(
    uploaded_file: BinaryIO, *, filename: str
) -> ChecklistCatalogPreflight:
    """Read the static checklist catalog from the four named worksheets."""
    workbook = open_xlsx_workbook(uploaded_file, filename=filename)
    try:
        sheet_names = set(workbook.sheetnames)
        discovered_sheet_names = []
        missing_sheet_names = []
        items = []
        for sheet_name, cadence in SHEET_CADENCES:
            if sheet_name not in sheet_names:
                missing_sheet_names.append(sheet_name)
                continue
            discovered_sheet_names.append(sheet_name)
            items.extend(_sheet_items(workbook[sheet_name], cadence))
        catalog = tuple(items)
        return ChecklistCatalogPreflight(
            candidates=catalog,
            items=catalog,
            issues=(),
            discovered_sheet_names=tuple(discovered_sheet_names),
            missing_sheet_names=tuple(missing_sheet_names),
        )
    finally:
        workbook.close()
