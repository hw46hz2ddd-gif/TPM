# Task 19A 故障统计服务交接

**日期：** 2026-12-02

**状态：** Task 19A 已完成；Task 19 整体仍未完成

## 已交付

- 新增内部只读服务 `apps.workorders.services.metrics.query_failure_metrics`。
- 接受时区感知半开窗口 `[period_start, period_end)`，以及可选的设备 UUID 和产线精确筛选。
- 只纳入非撤回、维修类型且分类为 `valid_failure` 的工单；开放与关闭工单均可计数。
- 已知发生时间使用 `occurred_at`；明确未知时使用 `discovered_at`；未记录、未知且无发现时间、或缺少维修明细时保留为不可归属，不回退到上报或创建时间。
- 停机数据显式区分 `complete`、`not_stopped` 和 `missing`；只汇总完整停机时长，不以零填充未停机或缺失数据。
- 汇总值从同一组不可变明细行派生，并返回不可归属明细供后续复核。

## 明确未交付

- 看板、页面、API、导出、权限或导航；
- 计划维护、逾期、点检整改等其他 Task 19 指标；
- 生产数据导入、MES 运行量、生产日历或纸面历史混算；
- Task 5 身份与角色授权；
- Task 19 整体验收或关闭。

## 公共接口

```python
query_failure_metrics(
    *,
    period_start: datetime,
    period_end: datetime,
    asset_id: UUID | None = None,
    production_line: str | None = None,
) -> FailureMetricsReport
```

`FailureMetricsReport` 提供窗口内有效故障数、完整非计划停机总时长、窗口内缺失停机数据数、不可归属故障数，以及对应的不可变明细元组。

## 变更文件

- `apps/workorders/services/metrics.py`
- `apps/workorders/tests/test_metrics.py`
- `docs/superpowers/specs/2026-12-02-failure-metrics-service-design.md`
- `docs/superpowers/plans/2026-12-02-failure-metrics-service.md`
- `CONTEXT.md`
- `STATUS.md`
- `docs/superpowers/plans/2026-11-30-equipment-maintenance-backlog.md`
- `docs/handoffs/2026-12-02-failure-metrics-service-handoff.md`

## 验证结果

- `env DEBUG=true uv run python manage.py test apps.workorders.tests.test_metrics --settings=config.test_settings --verbosity 1`: PASS（12 项）。
- `env DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 1`: PASS（172 项）。
- `env DEBUG=true uv run python manage.py check`: PASS（0 issues）。
- `env DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings`: PASS（No changes detected）。
- `./scripts/codex-check`: PASS。
- `git diff --check`: PASS。

## 剩余风险与阻塞

- Task 5 仍是首要外部输入阻塞项：身份提供方、稳定目录标识、人员/角色/范围映射、职责分离、生命周期和授权审计仍待 IT/业务批准。
- Task 19A 只提供内部统计口径；没有用户可见入口、权限边界或生产数据接入。
- 计划维护、逾期、点检整改、导出和正式验收仍依赖 Task 19 的其余前置任务。
- 当前 172 项全量套件已分别在内存 SQLite 和一次性 PostgreSQL 16.15 生产设置环境通过；PostgreSQL 验证包含全部 12 项 metrics 测试，验证后临时服务器、端口和目录均已清理。工厂正式 PostgreSQL 版本与环境仍需 IT 验收。
- 工厂正式 PostgreSQL、身份、网络、TLS、备份和运维参数仍未完成生产验证。

## 建议下一步

1. 继续取得并批准 `docs/handoffs/2026-12-02-task-5-identity-input-request.md` 的 IT/业务输入。
2. 输入到达后，按独立切片实现真实身份到操作人员、维护人员、设备工程师和工段长的授权映射。
3. 若 Task 5 仍无输入，先明确选择一个不依赖身份的最小维护结果；当前候选是 Task 7 的既有字段、状态和迁移兼容数据字典，而不是扩展 Task 19 页面或导出。
