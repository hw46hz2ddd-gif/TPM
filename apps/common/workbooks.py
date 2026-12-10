import zipfile
from pathlib import PurePath
from typing import BinaryIO


class WorkbookReadError(ValueError):
    def __init__(self, reason: str, *, original_value: str = ""):
        super().__init__(reason)
        self.reason = reason
        self.original_value = original_value


def open_xlsx_workbook(uploaded_file: BinaryIO, *, filename: str):
    """Open a read-only XLSX workbook. The caller must close the workbook."""
    if PurePath(filename).suffix.casefold() != ".xlsx":
        raise WorkbookReadError("只支持 .xlsx 格式的工作簿。", original_value=filename)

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
        raise WorkbookReadError("无法打开工作簿，请检查文件格式。", original_value=filename) from exc
    except Exception as exc:
        raise WorkbookReadError("无法读取工作簿，请检查文件格式或内容。", original_value=filename) from exc

    if has_vba_part or has_macro_content_type:
        raise WorkbookReadError("不接受包含宏的工作簿。", original_value=filename)

    uploaded_file.seek(0)
    try:
        from openpyxl import load_workbook
        from openpyxl.xml import DEFUSEDXML
    except ImportError as exc:
        raise WorkbookReadError("XLSX 导入依赖未安装，请启用 equipment-register 可选依赖。") from exc

    if not DEFUSEDXML:
        raise WorkbookReadError("XML 安全解析组件未启用，无法处理工作簿。")

    try:
        return load_workbook(uploaded_file, read_only=True, data_only=False)
    except Exception as exc:
        raise WorkbookReadError("无法读取工作簿，请检查文件格式或内容。", original_value=filename) from exc
