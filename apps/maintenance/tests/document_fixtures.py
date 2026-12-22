from ..document_input import DocumentList, DocumentRow


def doc01() -> DocumentList:
    return DocumentList("DOC-01", "3", "设备工程部合成样例", [
        DocumentRow("D", "V", "1", "complete", ["X", "Y"], "本页仅适用于 X 和 Y", "甲公司", number=21),
        DocumentRow("D", "V2", "1", "partial", ["示例"], "适用机型包括示例", "甲公司", number=22),
    ])
