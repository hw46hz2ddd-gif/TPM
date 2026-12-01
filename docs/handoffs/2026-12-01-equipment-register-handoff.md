# TPM 项目交接说明

更新日期：2026-12-01

交接范围：设备台账本地切片完成后的项目状态与下一步

## 当前状态

设备台账切片已实现并本地合并到 `main`。代码及其验证基线为提交 `2c7dec4`（`fix: harden equipment register edge cases`）；本交接文档随后作为独立文档变更加入。`main` 已包含该实现，本地分支未推送到 GitHub。

本次交付覆盖设备资料手动新增/编辑、设备编号搜索、UUID 档案、SVG 二维码、XLSX 模板与导入、失败批次异常记录和 CSV 报告。导入采用整批校验：存在错误时不创建任何设备。

二维码生产地址必须通过 `ASSET_PUBLIC_ORIGIN` 配置，以避免请求 Host 或端口影响二维码目标；本地 `DEBUG=true` 可使用当前请求源。生产环境仍未就绪，不能将当前实现视为可投入现场使用。

## 已验证内容

- `env DEBUG=true uv run python manage.py test --settings=config.test_settings --verbosity 2`：32 项通过；测试数据库为内存 SQLite。
- `env DEBUG=true uv run python manage.py check`：通过。
- `env DEBUG=true uv run python manage.py makemigrations --check --dry-run --settings=config.test_settings`：通过，无模型迁移差异。
- `./scripts/codex-check`：通过。
- 生产配置检查：提供必需数据库/主机设置及 `ASSET_PUBLIC_ORIGIN` 时通过；缺少该 origin 时按预期拒绝启动。

本机 PostgreSQL `127.0.0.1:5432` 未运行，因此没有验证 PostgreSQL 上的迁移和数据库特定行为。

## 关键实现与资料位置

- [设备台账代码](../../apps/assets/)：模型、表单、页面、搜索、二维码和导入服务。
- [设备台账设计](../superpowers/specs/2026-12-01-equipment-register-design.md)：字段、导入规则、二维码约束和生产待确认项。
- [设备台账实施计划](../superpowers/plans/2026-12-01-equipment-register.md)：任务拆分与实施记录依据。
- [项目待完成清单](../superpowers/plans/2026-11-30-equipment-maintenance-backlog.md)：跨模块任务、依赖和试点验收项。
- [STATUS.md](../../STATUS.md)：当前项目状态及最近验证结果。
- [CONTEXT.md](../../CONTEXT.md)：架构、领域约束和已确认决策。

## 接手时必须遵守

1. 先阅读仓库根目录 `AGENTS.md`，再阅读 `CONTEXT.md`、`STATUS.md` 和相关需求/计划文档。
2. 当前技术基线为 Python 3.12、Django 5.2 LTS、PostgreSQL 16、`uv`；生产兼容版本及依赖来源仍需 IT 确认。
3. 不得自行补造风险权重/等级阈值、宽限期、通知时点、MES 时效、身份方式、备份目标等未批准规则。
4. 继续产品功能时按项目 TDD 约定先写失败测试，再实现最小改动；边界应限于一个可见行为或维护结果。
5. 不增加多工厂、原生 App、备件库存、预测性维护或依赖云服务的核心流程，除非用户明确调整范围。

## 待完成事项

### 先完成业务与 IT 输入

- 待办清单任务 1–5：确认 MES 接口和计数规则、试点设备数据、风险评分规则、维护/点检/工单规则，以及厂内平台、身份和运维约束。
- IT 需确认生产 Python/Django/PostgreSQL 兼容性、可选依赖来源与安装审批、XLSX 上传大小限制、规范二维码域名和 TLS/反向代理设置。
- 设备工程师需提供清理后的约 80 台试点清单、责任人信息和真实 Excel 样表；在样表到位前，导入只支持已记录的中文表头及 snake_case 别名。

### 再扩展核心系统并完成试点验收

- 按待办清单推进任务 7–8 的剩余业务模型、身份/角色授权和审计能力，再扩展维护计划、MES、点检、维修工单和验收流程。
- 完成 PostgreSQL 实际迁移验证、真实工厂 Excel 导入演练、手机扫码与窄屏浏览器验收；核实未授权访问及设备不存在时的行为。
- 在生产启用前完成依赖、安全、上传限制、权限、审计、备份恢复和部署审批。

## 已知限制与延后项

- 全量测试在 SQLite 上通过；PostgreSQL 特定问题仍可能存在，需在可用的 PostgreSQL 环境复核。
- 真实手机扫码和窄屏浏览器渲染未做现场验收；二维码测试使用 Segno 生成结果比对载荷，尚未使用独立扫描器解码。
- 独立审查指出现有导入原子性测试在模拟冲突前即抛错，未直接证明“部分插入后回滚”。该次审查将此列为次要测试质量改进，暂缓；如后续修改导入事务或依赖其作为关键保证，应补充真实部分写入后失败的回归测试。
- 认证、角色、完整编辑审计、生产代理/TLS、IT 包源审批和上传大小限制仍是生产阻断项。

## 推荐的下一步

从待办清单任务 1–5 收集并记录业务/IT 决策和实际试点数据；达到可实现条件后，更新 `CONTEXT.md`、待办清单与 `STATUS.md`，再为下一项业务切片编写有明确验收条件的实施计划。
