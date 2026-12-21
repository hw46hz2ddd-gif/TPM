"""Resolve only exact current codes. Keep every unassigned source row."""

from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from apps.assets.models import Asset, normalize_asset_code

from .asset_plan_selection import AssetRef
from .legacy_rows import Issue, PreparedRow


@dataclass(frozen=True)
class Ownership:
    row: PreparedRow
    asset: AssetRef | None
    issues: tuple[Issue, ...]


def lookup_assets(rows):
    keys = sorted({row.asset_key for row in rows if row.asset_key})
    assets = dict.fromkeys(keys)
    for asset in Asset.objects.filter(asset_code_key__in=keys).only("asset_code_key", "asset_code", "name"):
        assets[asset.asset_code_key] = AssetRef(asset.pk, asset.asset_code, asset.name)
    return assets


def _conflicts(rows, assets):
    by_location = defaultdict(list)
    for row in rows:
        if row.location:
            by_location[row.location].append(row)
    result = {}
    for location, group in by_location.items():
        if len(group) == 1:
            continue
        codes = {r.asset_key for r in group if r.asset_key}
        tasks = {r.task_key for r in group if r.task_key}
        ids = {r.raw.asset_id for r in group if type(r.raw.asset_id) is UUID}
        # A current-code-only row also identifies an asset. A later UUID
        # can contradict that assignment even if no earlier UUID was supplied.
        for row in group:
            current = assets.get(row.asset_key)
            if current and row.raw.former_code is False and normalize_asset_code(current.asset_code) == row.asset_key:
                ids.add(current.id)
        if max(len(codes), len(tasks), len(ids)) > 1:
            result[location] = Issue("source_conflict", "location", "同一来源的设备或任务互相矛盾",
                                     tuple(r.position for r in group))
    return result


def _resolve(row, asset, conflict):
    issues = [conflict] if conflict else []
    if not row.asset_key:
        issues.append(Issue("asset_missing", "asset_code", "请补充有效的文本设备号"))
    elif row.raw.former_code is True:
        issues.append(Issue("asset_former", "asset_code", "旧设备号须人工核实"))
    elif asset is None:
        issues.append(Issue("asset_unknown", "asset_code", "请核实当前设备号"))
    elif normalize_asset_code(asset.asset_code) != row.asset_key:
        issues.append(Issue("asset_inconsistent", "asset_code", "请核实台账设备号与存储键"))
    if type(row.raw.former_code) is not bool:
        issues.append(Issue("asset_conflict", "former_code", "请核实旧号标记"))
    if any(i.path == "asset_id" for i in row.issues) or (
        asset and row.raw.asset_id is not None and row.raw.asset_id != asset.id
    ):
        issues.append(Issue("asset_conflict", "asset_id", "请核实设备 UUID 和当前编号"))
    if issues:
        return Ownership(row, None, tuple(issues))
    if row.raw.asset_id is None:
        issues.append(Issue("current_code_only", "asset_code", "仅按当前号定位，请核实是否复用"))
    return Ownership(row, asset, tuple(issues))


def assign_assets(rows, assets):
    conflicts = _conflicts(rows, assets)
    return tuple(_resolve(row, assets.get(row.asset_key), conflicts.get(row.location)) for row in rows)


def resolve_assets(rows: tuple[PreparedRow, ...]) -> tuple[Ownership, ...]:
    return assign_assets(rows, lookup_assets(rows))
