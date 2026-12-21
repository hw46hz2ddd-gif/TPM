import zipfile
from pathlib import PurePath
from typing import BinaryIO

_CONTENT_TYPES_NAME = "[Content_Types].xml"
_MISSING_DEPENDENCY = "XLSX 导入依赖未安装，请启用 equipment-register 可选依赖。"


class WorkbookReadError(ValueError):
    def __init__(self, reason: str, *, original_value: str = ""):
        super().__init__(reason)
        self.reason = reason
        self.original_value = original_value


def _archive_contains_macros(archive: zipfile.ZipFile) -> bool:
    members = archive.namelist()
    has_vba_part = any(name.replace("\\", "/").casefold() == "xl/vbaproject.bin" for name in members)
    manifests = [name for name in members if name.casefold() == _CONTENT_TYPES_NAME.casefold()]
    if not manifests and has_vba_part:
        return True
    if manifests != [_CONTENT_TYPES_NAME]:
        raise ValueError("Expected a single canonical content types manifest")

    from defusedxml import ElementTree

    content_types = ElementTree.fromstring(archive.read(_CONTENT_TYPES_NAME))
    return has_vba_part or any(
        "vbaproject" in element.attrib.get("ContentType", "").casefold()
        or "macroenabled" in element.attrib.get("ContentType", "").casefold()
        for element in content_types
    )


def _rewind(uploaded_file: BinaryIO, filename: str) -> None:
    try:
        uploaded_file.seek(0)
    except Exception as exc:
        raise WorkbookReadError("无法打开工作簿，请检查文件格式。", original_value=filename) from exc


def open_xlsx_workbook(uploaded_file: BinaryIO, *, filename: str, data_only: bool = False):
    """Open read-only with formulas visible by default. The caller must close it."""
    if PurePath(filename).suffix.casefold() != ".xlsx":
        raise WorkbookReadError("只支持 .xlsx 格式的工作簿。", original_value=filename)

    _rewind(uploaded_file, filename)
    try:
        with zipfile.ZipFile(uploaded_file) as archive:
            contains_macros = _archive_contains_macros(archive)
    except ImportError as exc:
        raise WorkbookReadError(_MISSING_DEPENDENCY) from exc
    except (OSError, zipfile.BadZipFile, zipfile.LargeZipFile) as exc:
        raise WorkbookReadError("无法打开工作簿，请检查文件格式。", original_value=filename) from exc
    except Exception as exc:
        raise WorkbookReadError("无法读取工作簿，请检查文件格式或内容。", original_value=filename) from exc

    if contains_macros:
        raise WorkbookReadError("不接受包含宏的工作簿。", original_value=filename)

    _rewind(uploaded_file, filename)
    try:
        from openpyxl import load_workbook
        from openpyxl.xml import DEFUSEDXML
    except ImportError as exc:
        raise WorkbookReadError(_MISSING_DEPENDENCY) from exc

    if not DEFUSEDXML:
        raise WorkbookReadError("XML 安全解析组件未启用，无法处理工作簿。")

    try:
        workbook = load_workbook(uploaded_file, read_only=True, data_only=data_only)
    except Exception as exc:
        raise WorkbookReadError("无法读取工作簿，请检查文件格式或内容。", original_value=filename) from exc

    # openpyxl derives this flag from the workbook part's declared content type.
    if workbook.template:
        workbook.close()
        raise WorkbookReadError("只支持 .xlsx 格式的工作簿。", original_value=filename)
    return workbook
