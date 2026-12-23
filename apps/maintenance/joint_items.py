"""Group applicable candidate checks by current draft item."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from .joint_cross import Cross, compare_related
from .joint_evidence import Check, Issue
from .joint_scope import Requirement, Scope

ALL = ("calendar", "roster", "documents", "signals")
_TITLES = ("存在待澄清问题", "资料未提供", "仅完成部分核对", "未具备试核条件", "核对未发现差异")


@dataclass(frozen=True)
class Finding(Issue):
    """One counted problem with each original target, position set and recommendation."""

    targets: tuple[date | tuple[str, str], ...]
    evidence: tuple[Issue, ...]


def _order(issue: Issue):
    source = ALL.index(issue.kinds[0]) if len(issue.kinds) == 1 else len(ALL)
    return issue.cause, source, issue.native_order, issue.positions


def _group_issues(issues: tuple[Issue, ...]) -> tuple[Finding, ...]:
    groups = defaultdict(list)
    for issue in sorted(issues, key=_order):
        # A calendar defect counts once even if both dates show it. A joint
        # scheduling question is specific to the date being compared.
        target = issue.target if len(issue.kinds) > 1 else None
        groups[issue.kinds, issue.code, target].append(issue)

    findings = []
    for group in groups.values():
        first = group[0]
        positions = defaultdict(set)
        for issue in group:
            for kind, indices in issue.positions:
                positions[kind].update(indices)
        locations = tuple((kind, tuple(sorted(positions[kind]))) for kind in first.kinds)
        advice = "。".join(dict.fromkeys(i.advice for i in group))
        targets = tuple(dict.fromkeys(i.target for i in group if i.target is not None))
        target = targets[0] if len(targets) == 1 else None
        findings.append(Finding(first.item_id, first.kinds, first.code, first.cause, target,
                                locations, first.native_order, advice, targets, tuple(group)))
    return tuple(findings)


@dataclass(frozen=True)
class Item:
    item_id: int
    requirement: Requirement
    checks: tuple[Check, ...]
    cross: Cross
    rank: int | None
    cause: int | None
    issues: tuple[Finding, ...]
    missing: tuple[str, ...]

    @property
    def title(self) -> str | None:
        return _TITLES[self.rank - 1] if self.rank else None

    @property
    def cells(self) -> tuple[tuple[str, str], ...]:
        required = {check.kind for check in self.checks}
        fallback = "pending" if self.requirement.pending else "na"
        if self.requirement.state in ("excluded", "unverified"):
            fallback = self.requirement.state
        return tuple((kind, "required" if kind in required else fallback) for kind in ALL)


def _rank(checks: tuple[Check, ...], cross: Cross, issues: tuple[Finding, ...], missing: tuple[str, ...]) -> int | None:
    if not checks:
        return None
    if issues:
        return 1
    if missing:
        return 2
    if all(c.progress == "blocked" for c in checks):
        return 4
    if cross.blockers or any(c.progress != "done" for c in checks):
        return 3
    return 5


def build_items(scope: Scope, checks: tuple[Check, ...]) -> tuple[Item, ...]:
    by_item = defaultdict(list)
    for check in checks:
        by_item[check.item_id].append(check)
    items = []
    for req in scope.rows:
        item_id = req.row.item.plan_item_id
        own = tuple(by_item[item_id])
        cross = compare_related(req, own)
        issues = _group_issues(tuple(i for check in own for i in check.issues) + cross.issues)
        missing = tuple(c.kind for c in own if not c.provided)
        rank = _rank(own, cross, issues, missing)
        cause = issues[0].cause if issues else None
        items.append(Item(item_id, req, own, cross, rank, cause, issues, missing))
    return tuple(items)
