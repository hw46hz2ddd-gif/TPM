from ..signal_input import SignalList, SignalRow


def sig01() -> SignalList:
    return SignalList("SIG-01", "2", "设备工程部合成资料", [
        SignalRow("A", "轴承温度", "T1", "高温报警", "人工复位", task_id="M02", number=18),
        SignalRow("A", "轴承温度", "T1", "高温报警", "人工复位", task_id="M02", number=19),
        SignalRow("A", "轴承温度", "T1", "高温预警", "自动复位", task_id="O01", number=20),
        SignalRow("A", "油压", "T2", "低压报警", "自动复位", number=21),
        SignalRow("A", "振动", "T3", "振动报警", "人工复位", task_id="M03", number=22),
        SignalRow("A", "振动", "T3", "振动报警", "自动复位", task_id="M03", number=23),
        SignalRow("B", "温度", None, "高温报警", "人工复位", task_id="M04", number=24),
    ])
