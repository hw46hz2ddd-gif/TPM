"""Select only the trusted tail, keeping chain, payload and source trust separate."""

from dataclasses import dataclass
from uuid import UUID

from .simulation_chain import read_chain
from .simulation_history import RoundSummary, _source_verified, _summary, template_versions
from .simulation_snapshot import Snapshot


@dataclass(frozen=True)
class Baseline:
    state: str
    notice: str
    source: str = ""
    summary: RoundSummary | None = None
    snapshot: Snapshot | None = None
    templates: tuple[tuple[UUID, int, int | None], ...] = ()


def read_baseline(asset_id: UUID) -> Baseline:
    chain = read_chain(asset_id)
    if chain.problem:
        return Baseline("最近轮次无法核实", "停写并人工核查轮次归属、连续性及决定")
    row = chain.latest
    if row is None:
        return Baseline("未模拟送审", "模拟送审仅供参考")

    state = {"pending": "待审", "returned": "退回", "checked": "模拟核对完成"}[row.state]
    notice = "待审锁定，暂不能编辑" if chain.pending else "本轮已解锁，决定只对应送审快照"
    summary, snapshot = _summary(row, [])
    if snapshot is None:
        return Baseline(state, notice, "快照无法核实", summary)
    source = "已核实" if _source_verified(row.version, snapshot) else "历史来源无法核实"
    return Baseline(state, notice, source, summary, snapshot, template_versions(snapshot))
