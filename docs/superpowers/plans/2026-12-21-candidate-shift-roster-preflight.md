# 第十八阶段 · 候选班表只读预检 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 工程师为一台设备提交一版逐班清单，能追查首期交接、冲突和跨夜归属的原始证据，附日历时能分别核对首期自然日和班次归属日。

**Architecture:** 先按值固定候选资料，用真实瞬间建立班次索引，分开记录时间事实和可采信的归属。只读一次最新稿的缺口报告，按明细匹配，复用候选日历的内存逐日诊断。报告保留正式待核和受限范围，不改变计划。

**Tech Stack:** 仓库已有 Python 3.12、Django 5.2、`dataclasses`、`datetime`、`zoneinfo`、Django 测试框架、内存 SQLite 与隔离 PostgreSQL 16。

**Spec:** Task 12 [已审定设计，尤其 §7 验收表](../specs/2026-12-21-candidate-shift-roster-preflight-design.md)（`6d72a6c`，批准记录 `3b33a35`）。**用户已批准计划 `ae7e033`，选择 A。八项实施、独立审查整改和双库验收已完成。** 见[实施与验收记录](#实施与验收记录)。分支仅保留在本地。

## Global Constraints

- 仅在 `codex/task12-phase-eighteen` 既有工作树使用合成资料。保留原工作区、工作树和全部分支。不接业务库，不推送、开 PR、合并或发布。
- 独立内部入口 `preflight_plan_roster(asset_id, *, roster, calendar=None)`。只接收设备 UUID、一版逐班清单和可选的一版逐日清单。适用性待人工核实，计划未指定候选版本。不选版、绑定、保存或验真。
- 只取当前可信的 `schedule` 待核。保留 `overnight`、`calendar`、厂家文件和其他缺口。不恢复历史项目、不改变责任分流、合单日、原首期、正式计数、送审锁或审批条件。仅供补资料，未批准、未生效、不可派工。
- 起止均带偏移。按班表当地午夜划分自然日，声明首尾日期均含。按真实瞬间比较 `[开始, 结束)`，另列恰逢结束。逐行查跨夜归属。空档只说“未提供班次记录”，不推断漏排、停工、缺勤或整期排齐。
- 不解释“班末”“交接前”等文字，不计算提前量、顺延、派工资格或下一到期时点。原日历查询及结果保持不变。
- 不锁业务行，不写库、文件、业务日志或持久缓存。不改输入，无授权或执行标志。不增加生产依赖、表、迁移、外部 API、页面、文件解析、人员排班或 MES 接入。真实时区、班表和跨夜依据仍待现场确认。

## Review Focus

1. **F1** 同引用异常行的可信一端恰好贴住交班点。该点是首期时须暂停归属，首期离开边界一微秒可能即可排除。两个方向分别测（任务 4）。
2. **F2** 回拨时同名时区的两个 01:30 相隔一小时，应能构成正时长班次，不能判为零时长或重复（任务 2、3）。
3. **F3** 第三条同起止记录补出矛盾日期，又有缺证或异源，须保留各原行，以归属冲突为主，不让输入顺序决定分类（任务 3）。
4. **F4** 日历能查到工作日，但日历来源为空或时区同偏移异名。暂停两日对照，仍显示班表证据（任务 6）。
5. **F5** 单独送审可能不改变班表所见。观察同次读取的完整缺口报告，验证送审状态和班表来自同一读点（任务 8）。

---

## 验收索引

| 设计 | 任务 | 必须观察到的结果 |
| --- | --- | --- |
| S01 | 4、6、7、8 | P-100 仅 O01 一行，A 收班和 B 开班同刻。可查或不附 C1，正式待核均为 4 |
| S02 | 1、4、8 | R1 版本 2 → 3 → 2，收班事实可复现，A、a、A01 分开，旧报告稳定 |
| S03 | 1、2、3、5 | 表头与行错误分离，重复行号仍可追踪。有效空表、无效范围和单日各有结果 |
| S04 | 2、4、5 | 偏移、跳时、回拨、溢出、可信单端和原时区均有独立断言 |
| S05 | 2、3、5 | 乱序、逆序、零时长、越界、末日次日午夜、连续空档按实际时间处理 |
| S06 | 4、5、7 | 首期五个位置和同引用交接都可区分，缺执行依据仍列事实及缺口 |
| S07 | 3、4、6、7 | 重复、异源、归属相斥、缺证、长短班冲突列全，不给唯一归属或查归属日 |
| S08 | 3、4、7 | B 可并行或交班，不能补 A。缺引用、缺时段、只有异常行与全局空档分开 |
| S09 | 2、4、6、7 | 两端日期、午夜、缺证、同日与矛盾日期均有依据或明确的待补项 |
| S10 | 6、7 | 两种日期用途各自查证，覆盖、休息、重复、冲突、缺证、错引用和时区问题互不替代 |
| S11 | 5、7 | 每个可信每班明细恰一行，含厂家底层每班，同 A 不合并，保留其他外部依赖 |
| S12 | 5、7、8 | 设备错误、无稿、规则未选、待重确认、换版、单侧、共用及历史损坏分别验证 |
| S13 | 7、8 | 四种状态、编辑保护、历史、原日历、输入、查询数、结果不可变性均可复核 |
| S14 | 8 | 改稿、配置、模板、送审各测三种事务，读点完整或有限重试后要求刷新 |

## 文件与依赖

下表和各任务的新增路径均相对 `apps/maintenance/`。任务 1 → 2 → 3 → 4 形成纯内存班表核对，任务 5 定位计划项，任务 6 只取两日证据，任务 7 组装，任务 8 接入唯一查询。按序实施，旧模块只读。

| 任务 | 生产文件 | 测试文件 | 可独立验收的行为 |
| --- | --- | --- | --- |
| 1 | `roster_input.py` | `tests/roster_fixtures.py`、`tests/test_roster_input.py` | 固定清单及逐字段追溯 |
| 2 | `roster_time.py` | `tests/test_roster_time.py` | 校验真实瞬间、边界和单行归属 |
| 3 | `roster_coverage.py` | `tests/test_roster_coverage.py` | 汇总区间、空档和所有冲突 |
| 4 | `roster_match.py` | `tests/test_roster_match.py` | 保留交接双方，判断唯一归属 |
| 5 | `roster_items.py` | `tests/test_roster_items.py`、扩充 `tests/roster_fixtures.py` | 限定可信明细和阻断原因 |
| 6 | `roster_calendar.py` | `tests/test_roster_calendar.py` | 对照两种用途的日历证据 |
| 7 | `roster_report.py` | `tests/test_roster_report.py` | 用同份缺口证据生成报告 |
| 8 | `asset_plan_roster.py` | `tests/test_asset_plan_roster.py`、`tests/test_roster_races.py` | 只读入口、并发与回归保证 |

## 执行约定

- 工作树根为 `/Users/louiswang/.codex/worktrees/task12-phase-eighteen/TPM`。先读 [AGENTS.md](../../../AGENTS.md)、[CONTEXT.md](../../../CONTEXT.md)、[STATUS.md](../../../STATUS.md) 与 [Task 12 待办](2026-11-30-equipment-maintenance-backlog.md)。只在计划获准后执行下列步骤。
- 每次从一条行为开始。代码块给出方法名和关键断言，局部变量由各步所列输入调用对应接口取得。每个独立行为重复“写测试 → 观察预期失败 → 最小实现 → 复跑 → 整理后复跑”。先在测试内访问新接口，新模块可在测试方法中用 `importlib.util.find_spec` 确认存在后再导入，首个行为断言必须使用真实输入。收集失败、拼写错误、夹具失败或跳过不算红灯。复用功能已满足的断言记作回归保护，不故意破坏旧代码。
- 纯计算用 `SimpleTestCase`，真实合成稿用 `TestCase`，并发用 `TransactionTestCase`。报告各层均为冻结数据类、元组及不可变标量。所有问题带表头字段、输入位置或明细身份，附原因及补正建议。每项记录红灯、绿灯、回归与本地提交号。每项末尾先确认仅包含所列路径。
- 在工作树根的同一 zsh 终端定义下列函数。`roster_tests` 可传去掉 `test_` 的模块名或 `模块.类.方法`，无参数跑 SQLite 全量。`3b33a35` 规划时 SQLite 全量实测 1,200 项，1,051 通过、149 跳过、0 失败。新功能需另验。
- `day` 在班表里指归属日，`natural` 指首期当地自然日。`current.counts` 依次是内部缺项、外部待核、涉及明细数。`formal` 保存独立的正式条件，不能用其长度代替外部待核数。

```sh
export PY=/Users/louiswang/Maintenance/TPM/.venv/bin/python DEBUG=true PYTHONDONTWRITEBYTECODE=1
roster_tests() {
  local part
  local -a labels
  labels=()
  for part in "$@"; do labels+=("apps.maintenance.tests.test_$part"); done
  "$PY" manage.py test --settings=config.test_settings -v 2 "${labels[@]}"
}
roster_commit() {
  local message="$1" file
  shift
  local -a files
  files=()
  for file in "$@"; do files+=("apps/maintenance/$file"); done
  git add -- "${files[@]}" && git diff --cached --check -- "${files[@]}" &&
    git commit -m "$message" -- "${files[@]}"
}
git rev-parse --show-toplevel
git status -sb
./scripts/codex-check && roster_tests
```

### Task 1: 固定一版班表与原始位置（S02、S03）

**Files:** 新建 `roster_input.py`、`tests/roster_fixtures.py`、`tests/test_roster_input.py`。

**Interfaces:**
- Consumes: 本模块定义 `Roster(ref: str, version: str, source: str, zone: str, start: date, end: date, rows: list[ShiftRow] | tuple[ShiftRow, ...])`。`ShiftRow(ref: str, start: datetime, end: datetime, day: date | None = None, evidence: str | None = None, sheet: str | None = None, number: int | None = None)`。
- Produces: `prepare_roster(roster: Roster) -> PreparedRoster`，含 `header: RosterHeader`、`rows: tuple[InputRow, ...]`、`issues: tuple[Issue, ...]`。表头含同名清洗字段、`raw`、`valid`、`range_valid`，行含同名清洗字段、`position`、`raw`、`issues`。无效字段可空。`Issue(position, field, code, reason, advice)` 的表头位置为 `None`。

- [x] **Step 1** 定义合成夹具 `r1() -> Roster`，用 `tests/calendar_fixtures.py` 的 `jan(n)`。表头为 `("R1", "2", "排班样例乙", "Asia/Shanghai", jan(8), jan(12))`。`at(n: int, hour: int) -> datetime` 返回 2027 年 1 月第 n 日整点、固定 +08:00。第 21 行 `ShiftRow("A", at(9,18), at(10,2), jan(9), "样例乙第 4 条", number=21)`，第 22 行 B 自 `at(10,2)` 至 `at(10,10)`，未填归属。用 `replace` 构造变体。
- [x] **Step 2** 先测清单中插入一个字典及另一条同号 A，修改原列表后旧值不变。再分别置空六个表头字段，测 NUL、非文本、`datetime` 冒充自然日、倒置、非法表名和 `number=True/0/-1`。外层对象、无序容器和迭代器形状错误须抛 `TypeError`。

```python
def test_positions_survive_bad_row_and_duplicate_numbers(self):
    assert [(x.position, x.number) for x in data.rows] == [(1, 21), (2, None), (3, 21)]
    assert [(i.position, i.field) for i in data.issues] == [(2, "row")]
def test_header_and_row_errors_coexist(self):
    assert not bad.header.valid and not bad.header.range_valid
    assert {(None, "start"), (1, "number")} <= {(i.position, i.field) for i in bad.issues}
    assert all(i.reason and i.advice for i in bad.issues)
def test_exact_text_and_safe_raw(self):
    assert (clean.header.version, clean.rows[0].ref, clean.rows[0].raw.ref) == ("02", "a01", " a01 ")
    assert clean.rows[0].evidence == "=原文" and clean.rows[0].number is None
def test_required_header_fields(self):
    assert all(not x.header.valid for x in missing_fields)
    assert all(not x.header.valid for x in pseudo_zones)
    assert one_day.header.range_valid and not reversed_dates.header.range_valid
```

- [x] **Step 3** 跑 `roster_tests roster_input`。首例应因缺少固定输入行为失败，后续分别观察位置被覆盖、误收布尔值或未保留原文等断言。
- [x] **Step 4** 在 `roster_input.py` 实现上述接口。外层限准确类型和 list/tuple，先固定顺序再从 1 编号。缺省行号允许，重复行号不去重。文本只 trim，拒绝空白、非文本、NUL。日期严格用 `type(x) is date`，行号为严格正整数。`range_valid` 只看两日非空且有序。沿用 `calendar_input._named_zones()` 的允许集并验证 `ZoneInfo` 可加载，挡住 `Factory/localtime/posixrules`。安全原值仅复制标量，时间保留墙钟、偏移和已有时区名，拒绝无法可靠快照的值，不持有可变时区或任意对象。保留“未填”和“已填无效”的区别。不访问链接、执行公式或因单行失败丢弃其余行。
- [x] **Step 5** 跑 `roster_tests roster_input calendar_input`，整理后全绿，零 SQL。可选追溯错误只影响相应字段。
- [x] **Step 6** 提交 `roster_commit "Freeze roster inputs with traceable row diagnostics" roster_input.py tests/roster_fixtures.py tests/test_roster_input.py`。

### Task 2: 核实当地时刻、覆盖边界与逐行归属（S03–S05、S09、F2）

**Files:** 新建 `roster_time.py`、`tests/test_roster_time.py`。

**Interfaces:**
- Consumes: 任务 1 的 `PreparedRoster`、`RosterHeader`、`InputRow`。
- Produces: `resolve_times(data: PreparedRoster) -> TimedRoster`，保存 `data`、`bounds: Span | None`、`rows: tuple[TimedRow, ...]`、`issues`。`Span(start, end)` 为带 UTC 时区的两个瞬间。`TimedRow(row, start, end, state, day, basis, issues)` 保留独立可信的 UTC 端点，状态为 `inside/outside/invalid/unknown`。`day` 只存单行有据日期。`TimedRoster.issues` 汇总表头、边界和逐行问题。
- Produces: `locate_due(header: RosterHeader, due: datetime | None) -> Due`，含 `original_iso, original_zone, instant, local, day_delta, blockers`。`instant` 为 UTC，`local` 为班表当地时间，保留数值偏移与原命名时区，缺失或不可换算时相应字段为空。

- [x] **Step 1** 先测纽约 `2027-11-07 01:30`，起止分别用同一个 `ZoneInfo("America/New_York")` 的 `fold=0/1`。再测纽约 `2027-03-14 02:30-05:00`、上海行误写 +09、无偏移、零长、倒序、`datetime.max` 配 UTC 转上海及首期由 UTC 换算到前一天。计划首期允许来自任意可靠时区。
- [x] **Step 2** 测单日、结束恰为末日次日 00:00、再多一微秒、开班早于起界、`date.max` 末日溢出。分别用 `Pacific/Apia` 的 2011-12-30 和 `America/Havana` 的 2020-11-01 作为起日，验证午夜不存在或有歧义。逐行测归开班日、收班日、多日班中间日、仅日期、仅依据、均缺、界外、恰在次日午夜结束、同日和同日矛盾。

```python
def test_fold_is_one_elapsed_hour(self):
    assert (fold.start.isoformat(), fold.end.isoformat()) == ("2027-11-07T05:30:00+00:00", "2027-11-07T06:30:00+00:00")
    assert fold.day == date(2027, 11, 7) and fold.basis == "起止同日"
def test_bad_endpoints_do_not_create_a_shift(self):
    assert spring.start is None and spring.end is not None
    assert all(x.state == "invalid" for x in (spring, wrong_offset, naive, zero, reversed_row))
    assert overflow.blockers == ("conversion_failed",) and overflow.local is None
def test_right_midnight_is_only_a_valid_end(self):
    assert (exact.state, late.state, early.state) == ("inside", "outside", "outside")
    assert at_limit.blockers == ("outside",) and at_limit.local.date() == jan(13)
    assert all(x.bounds is None and x.issues for x in (skipped, ambiguous, max_date))
def test_due_preserves_zone_and_direction(self):
    assert ny1.original_zone == ny2.original_zone == "America/New_York"
    assert ny1.instant != ny2.instant and ny1.original_iso != ny2.original_iso
    assert (forward.day_delta, backward.day_delta) == (1, -1)
def test_attribution_requires_its_own_evidence(self):
    assert [x.day for x in cases] == [jan(9), jan(10), jan(10), None, None, None, None, None, jan(10), None]
    assert [i.field for i in no_evidence.issues] == ["evidence"]
    assert {i.field for i in neither.issues} == {"day", "evidence"}
```

- [x] **Step 3** 跑 `roster_tests roster_time`，预期回拨被判零长、错误偏移被采纳或缺证行被赋日期的对应断言先红。
- [x] **Step 4** 在 `roster_time.py` 实现 `resolve_times`。每端独立经 UTC 往返到表头时区，比对原墙钟、微秒和显式偏移，异常或溢出只标该端。仅两端可信且严格递增才有区间。按当地起止日期判断跨夜，含次日零点。跨夜要求明示日 ∈ [起日, 末日] 且有非空本行依据。同日自动给“起止同日”，另填无效或矛盾日期暂停归属。归属问题不删时间。可选追查字段不阻断。
- [x] **Step 5** 按起日午夜、止日次日午夜分别枚举两种 fold，往返后按 UTC 去重。非唯一、溢出时指出具体边界，停止依赖该边界的推断，仍保留可靠端点及独立行诊断。完整落入才标 `inside`，不裁剪。`locate_due` 按原瞬间转当地，保留 `isoformat()` 与已有 `tzinfo.key`，用当地日期差标明方向。仅依靠表头日期判断首期越界，不能把右端合法收班当成首期在界。无效表头、缺首期、换算失败分别记 `invalid_header/missing_due/conversion_failed`。边界未知不虚构覆盖结论。
- [x] **Step 6** 跑 `roster_tests roster_input roster_time calendar_dates`，全绿。回拨样例的两次首期和本地转换结果均能追溯到不同的 UTC 瞬间。
- [x] **Step 7** 提交 `roster_commit "Resolve roster instants and per-shift attribution evidence" roster_time.py tests/test_roster_time.py`。

### Task 3: 计算空档并列全重复、冲突及并行记录（S03、S05、S07、S08、F2、F3）

**Files:** 新建 `roster_coverage.py`、`tests/test_roster_coverage.py`。

**Interfaces:**
- Consumes: `resolve_times(data: PreparedRoster) -> TimedRoster`。
- Produces: `analyze_roster(data: PreparedRoster) -> RosterCoverage`，含 `timed, ordered, unlocated, gaps, groups, pairs, issues, counts, affected`。`ordered/unlocated` 为位置元组，`gaps: tuple[Span, ...] | None`，`counts` 为输入数和能定位数，`affected` 按码列去重位置。`Group(code, positions, reason, advice)` 记录同引用同起止组，`Pair(kind, positions, start, end)` 记录实际交集或同刻交接。`RosterCoverage.for_ref(ref: str) -> tuple[TimedRow, ...]` 包括该引用的异常行。

- [x] **Step 1** 测 R1 倒序、仅一班、空表、单日、坏日期、无引用、越界及异常行。R1 应有北京时间 8 日 00:00 至 9 日 18:00、10 日 10:00 至 13 日 00:00 两段空档。再测回拨前后同为 01:10 至 01:20 的两班，偏移分别为 -04 和 -05。
- [x] **Step 2** 同引用同起止组用 A 的副本依次改表名与行号、依据、日期、缺必需资料。第三行给相反的有效日期，前两行之一缺证，再反转行序。另造 10 日同 A 长班 01–10、短班 02–03 和 06–07，并行用例单用长班 A 和 01:00 至 03:00 的 B。

```python
def test_union_and_counts(self):
    assert reverse.ordered == (2, 1) and reverse.counts == (2, 2)
    assert [(s.start, s.end) for s in reverse.gaps] == [(utc(8, 0), utc(9, 18)), (utc(10, 10), utc(13, 0))]
    assert empty.gaps == (empty.timed.bounds,) and bad_range.gaps is None
    assert folds.groups == () and folds.counts == (2, 2)
def test_duplicate_priority_in_both_orders(self):
    assert [c.groups[0].code for c in variants] == ["duplicate", "different_evidence", "day_conflict", "insufficient"]
    assert variants[1].groups[0].reason == "重复待核，依据不同"
    for c in (three, reversed_three):
        assert (c.groups[0].code, c.groups[0].positions) == ("day_conflict", (1, 2, 3))
        assert any(i.field == "evidence" for i in c.timed.issues)
def test_all_direct_overlaps(self):
    assert [(p.positions, p.start, p.end) for p in long_shift.pairs] == [
        ((1, 2), utc(10, 2), utc(10, 3)), ((1, 3), utc(10, 6), utc(10, 7))]
    assert dict(long_shift.affected)["overlap"] == (1, 2, 3)
    assert [p.kind for p in cross_ref.pairs] == ["parallel"]
```

- [x] **Step 3** `utc(n, h)` 在测试内用 `at(n, h).astimezone(UTC)`。跑 `roster_tests roster_coverage`，确认漏首尾空档、只比较相邻行或错误归组的断言失败。
- [x] **Step 4** 在 `roster_coverage.py` 实现 `analyze_roster`。保留原序，另按 UTC 开始、结束、引用、位置排列可定位行。不能定位的按输入位置单列。计数以能核实正长时段为准，另标越界、缺引用等原因。仅 `inside` 且有引用的行取时间并集，包含重复、冲突及缺归属证据的时段。游标取最远结束，空档按连续区间返回，未知范围用 `None`。有影响的不确定行加“另有无法定位的记录”。不按分钟或日期展开。
- [x] **Step 5** 建引用及起止索引。同引用相同 UTC 起止整组比较，明示归属日期相异优先，随后为必需资料不足、同日非空依据不同、完全重复。比较原明示日期时不能丢掉缺依据行的日期，逐行问题另存。跨不同起止按时间扫描所有仍相交或贴边的行，逐对列正长交集，同引用记 `overlap`，异引用记 `parallel`，首尾贴合只列 `handover`。同起止异引用也保留并行事实。相同组不另算班次冲突。越界行保留完整区间供排扰，不填空档。
- [x] **Step 6** 跑 `roster_tests roster_time roster_coverage`，全绿。复核相邻交接无虚假空档，问题次数不计作行数。
- [x] **Step 7** 提交 `roster_commit "Report roster gaps and every related source interval" roster_coverage.py tests/test_roster_coverage.py`。

### Task 4: 在交班点按引用列事实并排除干扰（S01、S02、S04、S06–S09、F1）

**Files:** 新建 `roster_match.py`、`tests/test_roster_match.py`。

**Interfaces:**
- Consumes: `RosterCoverage`、已定位首期的 UTC 瞬间和清洗后的计划引用。
- Produces: `match_shift(coverage: RosterCoverage, ref: str, instant: datetime) -> Match`。`Match(state, facts, related, blockers, day, basis, advice)` 中 `Fact(position, ref, relation)` 同列本项和旁证，`related` 为同引用相关及直接干扰的原位置元组（去重升序），`day: date | None` 仅在唯一时给出。没有可查关系时分别用 `no_ref/no_period/unlocated`，有关系用 `matched`，归属能否确定另看阻断和日期。

- [x] **Step 1** 单独 A，在开始前 1 微秒、开始、班内、结束、结束后 1 微秒调用。再测 R1、B 提早到 01:00、B 改为 A、仅 B、A 在别时、仅异常 A、A 改为 a 或 A01。第 3 任务的各类同起止组及长短班均复用输入，长班首期选 09:00。
- [x] **Step 2** 逐例给第 21 行增加一条异常 A。只有可信开始依次取 11 日、10 日 02:00、02:00 前 1 微秒。只有可信结束依次取 8 日、9 日 18:00、18:00 后 1 微秒。再测两端无效、两端矛盾、其他引用、缺引用、已越界但能排除、越界相交和仅触及首期。后三项在 R1 的 8–12 日范围下分别用 7 日 18:00 至 8 日 02:00、7 日 18:00 至 9 日 19:00、10 日 02:00 至 13 日 01:00，首期都取 10 日 02:00。

```python
def test_handover_and_exact_reference(self):
    assert relations == [(), ("start",), ("inside",), ("end",), ()]
    assert [(x.position, x.ref, x.relation) for x in r.facts] == [(1, "A", "end"), (2, "B", "start")]
    assert (r.day, r.basis, early_b.day) == (jan(9), "样例乙第 4 条", jan(9))
    assert same_ref.day is None and same_ref.related == (1, 2)
    assert [x.state for x in (only_b, elsewhere, bad_a, lower, padded)] == ["no_ref", "no_period", "unlocated", "no_ref", "no_ref"]
    assert only_b.facts[0].ref == "B" and only_b.day is None
def test_single_endpoint_and_exact_contact(self):
    assert start_only_at_end_due == [jan(9), None, None]
    assert end_only_at_start_due == [jan(9), None, None]
    assert just_inside_end.day == just_inside_start.day == jan(9)
    assert [x.day for x in (neither, reversed_row, other_ref, unnamed)] == [None, None, jan(9), jan(9)]
    assert [x.day for x in (far, crosses, touches_due)] == [jan(9), None, None]
def test_full_shift_is_affected(self):
    assert long_at_nine.related == (1, 2, 3) and long_at_nine.day is None
    assert all(x.day is None and x.blockers and x.facts for x in disputed)
    assert "请补 A 班本次跨夜归属依据" in missing.advice
```

- [x] **Step 3** 跑 `roster_tests roster_match`，预期缺收班事件、不恰当地任选首行或单端条件放宽时失败。
- [x] **Step 4** 在 `roster_match.py` 实现 `match_shift`。对范围内每行只报一种关系，分别查恰逢开始、严格班内及恰逢结束。只用精确同引用判断匹配，其他引用仅列旁证。不存在该引用提示核对引用，有可定位行但无对应时段提示补首期时段，只有异常行先补正。只有越界行时提示扩大覆盖范围，不能按缺引用处理。保留直接冲突伙伴，包括首期未落入交集的情况。同引用多条相关、重复、冲突或归属有问题一律不定唯一日期。相接但不触及首期的正常邻班不阻断。
- [x] **Step 5** 唯一相关班为 `[s,e)`、首期为 `t`。同引用异常行仅可信开始 `u` 时只在 `u >= e and u > t` 排除，仅可信结束 `v` 时只在 `v <= s and v < t` 排除。贴边时将 `t` 向班内移 1 微秒重测。两端矛盾或均不可用一律不能排除。两端可靠的越界行 `[u,v)` 在 `max(s,u) < min(e,v)` 或 `u <= t <= v` 时阻断。不得填补缺端，无法排除的原位置进入 `related`。其他引用、缺引用及可选行号错误不抹去可信班次。
- [x] **Step 6** 跑 `roster_tests roster_coverage roster_match`，全绿。确认无依据仍保留双方交接，任何试核都不消费执行依据文字。
- [x] **Step 7** 提交 `roster_commit "Keep handover evidence and withhold ambiguous shift dates" roster_match.py tests/test_roster_match.py`。

### Task 5: 逐项选取当前可信的排班待核（S03–S06、S11、S12）

**Files:** 新建 `roster_items.py`、`tests/test_roster_items.py`，扩充 `tests/roster_fixtures.py`。

**Interfaces:**
- Consumes: [当前稿](../../../apps/maintenance/activation_current.py) `Current`、[逐项缺口](../../../apps/maintenance/activation_items.py) `Gap`、`locate_due(header: RosterHeader, due: datetime | None) -> Due`。
- Produces: `select_shifts(current: Current, header: RosterHeader) -> Selection`。`Selection(state, items)` 中 `items: tuple[ShiftItem, ...]`，每项含 `schedule: Gap`、同项 `overnight/calendar: Gap | None`、`ref, shift_basis, calendar_ref`（可空文本）、`due: Due`、`blockers: tuple[str, ...]`、`notice`。夹具 `MixedRosterFixture(SimulationFixture).mixed(self) -> None` 供任务 7、8 复用。

- [x] **Step 1** 造真实同稿三项共用 A。沿用 `tests/test_asset_plan_triggers.py` 的 `TriggerFixture.catalog` 写法，在 `workbook_bytes` 已有 O-1 的 Other 页追加维护 M02、M03，保留原始日、周项目。按 `tests/inspection_fixtures.py` 的 `add_other` 做法复制对应角色的条目，按 M02、O-1、M03 发布，`self.save(self.both, extra, expected_number=1)` 后重取第 2 稿及顺序主键。用 `self.review(*judgments, draft_number=2)` 一次复核周项适用、日项排除、三项均适用。周项用 `TIME`，M02、O-1 用 `dict(SHIFT, first_due=at(10,2))`，M03 在此基础上设 `rule="manufacturer", underlying="shift", document="D", model="X", revision="V", page="1"`。分别一次 `maintain` 和 `inspect_save`。另按 `tests/test_activation_items.py` 用 `assess("other", values)`、`assess_inspection` 和 `item_gaps(row, None)` 测非每班矩阵。
- [x] **Step 2** 用 `SimulationFixture.add_other()` 后只对 `self.other_o` 选适用，`inspect_save(TriggerChange(self.other_o, "save", {"rule":"shift"}))` 后 `applicable(self.other_o, expected=1)` 造待重确认，与无效表头叠加。另测缺 `shift_basis` 或 `calendar`、无首期、换算溢出、范围外及 A 与 R1 不同。范围断言用互相独立的稿件，依次取新设备、两项排除且已豁免、未复核、仅 Other 点检适用且另两项已排除但未选规则、已生效模板换版、共用复核损坏。

```python
def test_select_each_current_item_once(self):
    assert [(x.schedule.position, x.schedule.task_id, x.ref) for x in items] == [(3, "M02", "A"), (4, "O-1", "A"), (5, "M03", "A")]
    assert all(x.overnight.item_id == x.calendar.item_id == x.schedule.item_id for x in items)
    assert current.counts == (0, 11, 4)
    assert [g.code for g in current.gaps if g.task_id == "M03"] == ["document", "calendar", "schedule", "overnight"]
    assert all(not s.items for s in non_shift)
    assert nested_inspection.schedule.role == "operator" and nested_inspection.schedule.rule == "manufacturer"
def test_independent_blockers(self):
    assert set(blocked.blockers) == {"reconfirm", "invalid_header", "missing_ref", "missing_due"}
    assert not no_basis.blockers and not no_calendar.blockers
    assert "outside" in outside.blockers and "conversion_failed" in overflow.blockers
    assert "计划未指定班表版本" in outside.notice and "按 R1 第 2 版试核" not in outside.notice
def test_scope_is_not_inferred_from_an_empty_list(self):
    assert [x.state for x in selections] == ["no_draft", "none", "pending", "unselected", "reselect", "unknown"]
```

- [x] **Step 3** 跑 `roster_tests roster_items`，确认按引用去重、把三种待核算三项或无条件沿用旧参数会失败。
- [x] **Step 4** 在 `roster_items.py` 实现 `select_shifts`。仅 `current.gaps` 中 `kind=="external" and code=="schedule"` 驱动，按 `(item_id, position)` 关联、保留原序和原 Gap，从 `dict(schedule.values)` 取 `shift/shift_basis/calendar/first_due`。重确认与缺引用叠加首期全部可判原因。只删引用首尾空白。无阻断才写“按 R1 第 2 版试核”，有阻断只标候选身份。缺班内依据与缺日历引用留在原缺口。
- [x] **Step 5** 区分无稿、可信且无每班项、待判断、`missing` 的 `rule/underlying`、模板须重选和无法核实。只用可信 `gaps`，不从 `reference`、历史或规则文字补项。有可信项时保留 `selected` 或 `partial` 和其余原始诊断。没有匹配项而同时存在多种未决原因时，列出全部对应明细，未知范围优先，不能显示为零。非每班组含普通日历、双触发、状态、运行量、厂家未选或底层非每班、排除及待判断，另验点检厂家底层每班入选。跑 `roster_tests roster_items activation_items activation_current trigger_rules`，全绿，选取过程 `assertNumQueries(0)`。
- [x] **Step 6** 提交 `roster_commit "Select verified shift dependencies by current draft item" roster_items.py tests/roster_fixtures.py tests/test_roster_items.py`。

### Task 6: 按两种用途分别取候选日历证据（S01、S07、S09、S10、F4）

**Files:** 新建 `roster_calendar.py`、`tests/test_roster_calendar.py`。只读复用 [calendar_input.py](../../../apps/maintenance/calendar_input.py) 和 [calendar_coverage.py](../../../apps/maintenance/calendar_coverage.py)。

**Interfaces:**
- Consumes: 任务 5 的 `ShiftItem`、班表时区名、可空的唯一归属日及 `calendar_coverage.Coverage | None`。日历准备方式为 `summarize(prepare(candidate))`。
- Produces: `compare_days(item: ShiftItem, zone: str | None, attributed: date | None, calendar: Coverage | None) -> Comparison`。`Comparison(state, natural, attributed, reasons, advice)` 两栏为 `DayEvidence | None`，`DayEvidence(day: date, state: str, positions: tuple[int, ...], rows: tuple[Row, ...], work: bool | None, adjusted: bool | None, evidence: str | None, reason: str, advice: str)`。`Row` 来自 `calendar_input`。

- [x] **Step 1** 以 `CalendarFixture.calendar_p100()`、`sample()` 及任务 5 的 O01 为基准。测未附、归属未定、同为 10 日、只覆盖其中一天、休息、同日两行相同或相反、调休缺依据。逐个替换来源为空、引用 C2、计划引用缺失、时区 `Asia/Singapore`，再用 `" C1 "` 验证只去首尾空白。

```python
def test_calendar_provenance(self):
    assert (c.natural.day, c.natural.state) == (jan(10), "missing")
    d = c.attributed
    assert (d.day, d.positions, d.rows[0].number, d.work, d.adjusted, d.evidence) == (jan(9), (2,), 9, True, True, "通知甲第 1 条")
    assert unresolved.natural == c.natural and unresolved.attributed is None and "未定" in unresolved.advice
    assert same.natural is same.attributed and same.natural.day == jan(10)
def test_each_calendar_problem_is_local(self):
    assert [x.natural.state for x in cases] == ["outside", "usable", "duplicate", "conflict", "insufficient"]
    assert all(x.attributed == baseline.attributed for x in cases)
    assert other.attributed.state == "outside" and other.natural.state == "missing"
    assert rest.natural.work is False and "核对" in rest.advice
def test_valid_calendar_header_and_equal_zone_names_required(self):
    assert absent.state == "not_provided"
    assert all(x.state == "blocked" and x.natural is None and x.attributed is None for x in mismatches)
    assert all(v in zone_error.advice for v in ("Asia/Shanghai", "Asia/Singapore"))
    assert all(v in ref_error.advice for v in ("C1", "C2"))
```

- [x] **Step 2** 跑 `roster_tests roster_calendar`，预期只看 `Coverage.at` 时会错误显示 9 日记录，使坏来源用例失败。用相同偏移代替时区名称相等也应失败。
- [x] **Step 3** 在 `roster_calendar.py` 实现 `compare_days`。先看未提供、项目阻断、`calendar.data.header.valid`、本项日历引用和时区名精确匹配，列全原因与双方值。仅可定位首期时按 `item.due.local.date()` 查询，不要求班次命中。归属未定不发起第二次查询。按日期去重调用 `Coverage.at(day)`，同日共用证据，分别保留两栏。按 `positions` 从 `calendar.data.rows[p-1]` 回查原行。非 `usable` 不给工作、调休或确定依据，保留各原说法、原因及补法。休息只提示核对，不查下一工作日。
- [x] **Step 4** 跑 `roster_tests roster_calendar calendar_input calendar_coverage`，全绿。测试中 `end=jan(9)` 只让自然日越界，`start=jan(10)` 只让归属日越界。给 10 日加 `DayRow(jan(10), False, False)` 测休息，同日重复、工作相反、单行 `adjusted=True` 缺证分别测试。
- [x] **Step 5** 提交 `roster_commit "Compare first and attributed days against one calendar" roster_calendar.py tests/test_roster_calendar.py`。

### Task 7: 用一份当前稿证据组装报告并隔离损坏（S01、S06–S13）

**Files:** 新建 `roster_report.py`、`tests/test_roster_report.py`。

**Interfaces:**
- Consumes: `RosterCoverage`、`GapReport`、可空的日历 `Coverage`，调用 `select_shifts`、`match_shift` 和 `compare_days`。
- Produces: `build_roster_report(coverage: RosterCoverage, gaps: GapReport, calendar: Coverage | None) -> RosterReport`。报告含 `coverage, calendar_header, calendar_issues, current, formal, scope, selection_state, lines, notice`。仅取日历表头和表头问题，逐日证据随项目列出。`Line(item: ShiftItem, match: Match | None, days: Comparison, message: str, advice: str)`。

- [x] **Step 1** `CalendarFixture.calendar_p100()` 后先获取真实 `read_plan_activation_gaps(self.asset.pk)`。用同份证据、R1 与有无 C1 两次组装。在 `assertNumQueries(0)` 内完整遍历和 `asdict`。删除 A 依据、去掉 A、同 A 两份不同依据、A/B 交接改成 A/A、A 仅有无效时间、缺班内执行依据、首期阻断分别重测。异源时保留 R1 的 B 和两条 A。缺 `shift_basis` 用全新 P-100 在第 6 批后按 `number=6, review=5, expected_round=2` 再保存点检，取当前完整参数仅删除该键，传 `remove=("shift_basis",)`。

```python
def test_p100_one_line_with_or_without_calendar(self):
    for r in (without_c1, with_c1):
        o, = r.lines
        h = r.current.header
        assert (h.asset.asset_code, h.draft_number, h.review_number, h.config_number, h.inspection_number) == ("P-100", 3, 5, 3, 6)
        assert (o.item.schedule.task_id, o.item.ref, o.item.shift_basis) == ("O01", "A", "班末")
        assert o.item.due.original_iso == "2027-01-09T18:00:00+00:00"
        assert (o.item.due.local.isoformat(), o.item.due.day_delta) == ("2027-01-10T02:00:00+08:00", 1)
        assert [(f.ref, f.relation) for f in o.match.facts] == [("A", "end"), ("B", "start")]
        assert o.match.day == jan(9) and r.current.counts == (0, 4, 2)
        assert [(g.task_id, g.code) for g in r.current.gaps] == [("M01", "calendar"), ("O01", "calendar"), ("O01", "schedule"), ("O01", "overnight")]
        assert (r.current, r.formal, r.scope) == (gaps.current, gaps.formal, gaps.scope)
    assert without_c1.lines[0].days.state == "not_provided"
    assert with_c1.lines[0].days.natural.state == "missing" and with_c1.lines[0].days.attributed.adjusted
def test_only_the_unresolved_date_is_withheld(self):
    assert all(x.days.natural.day == jan(10) and x.days.attributed is None for x in unresolved)
    assert different_sources.match.day is None and len(different_sources.match.facts) == 3
    assert no_basis.match.day == jan(9) and any(g.field == "shift_basis" for g in incomplete.current.gaps)
    assert blocked.message == "未试核" and blocked.match is None and blocked.days.natural is None
    assert len(mixed.lines) == 3 and all(x.match.day == jan(9) for x in mixed.lines)
```

- [x] **Step 2** 对 S12 每种损坏开独立测试方法，使用新 `SimulationFixture.ready()`。该夹具默认首期为 2020 年，先用 `inspect_save(TriggerChange(self.other_o, "save", dict(SHIFT, first_due=at(10,2))), number=1)` 使其命中，再取基准。除指定变更外不动其他来源。下列 `_writer` 仅用于测试库造损坏。
  - 共用复核单独损坏时，基准先断言一条可定位的点检，`ApplicabilityItem._writer.filter(plan_item_id=self.m).update(note="")` 应只命中一行。**不替换模板，不损坏任一侧计数器。**
  - 单独 `TriggerCounter._writer.update(number=3)` 或 `InspectionCounter._writer.update(number=4)`。另用 `MixedRosterFixture.mixed()` 损坏点检侧，验证两个维护班次仍在。
  - 单独 `replace_template()`。历史组用 `seed_round("returned")`、`seed_round("checked", number=2)`，仅 `PlanReviewRound._writer.filter(number=1).update(payload={})`。另测仅最新历史快照损坏但当前稿完好。

```python
def test_shared_review_damage_without_template_replacement(self):
    assert before.current.counts == (0, 4, 2) and before.lines[0].match.day == jan(9)
    assert changed == 1 and broken.current.replacements == ()
    assert [(p.area, p.code) for p in broken.current.problems] == [("review", "review_inconsistent")]
    assert broken.current.header.review_number is None and broken.current.counts == (None, None, None)
    assert (broken.current.rows, broken.current.gaps, broken.lines) == ((), (), ())
def test_partial_scope(self):
    assert partial.current.coverage == "仅统计已核实部分" and partial.current.counts == (0, 3, 1)
    assert [x.item.schedule.item_id for x in partial.lines] == [self.other_o]
def test_inspection_damage(self):
    assert no_inspection.current.counts == (0, 1, 1) and no_inspection.lines == ()
def test_mixed_draft_keeps_maintenance_after_inspection_damage(self):
    assert partial.current.counts == (0, 8, 3)
    assert [x.item.schedule.task_id for x in partial.lines] == ["M02", "M03"]
def test_reselection(self):
    assert stale.current.state == "须重选" and stale.current.reference and stale.lines == ()
def test_only_older_round_damaged(self):
    assert history.simulation.number == 2 and history.simulation.state == "模拟核对完成"
    assert after.current == before.current and after.lines == before.lines
def test_only_latest_snapshot_damaged(self):
    assert history.simulation.source == "快照无法核实" and after.lines == before.lines
```

- [x] **Step 3** 跑 `roster_tests roster_report`，预期尚无报告，或把两日混用使 P-100 断言失败。逐一观察完整样例、阻断项、可信侧与损坏隔离。
- [x] **Step 4** 在 `roster_report.py` 实现组装。候选身份及空档与原稿分区，沿用 `gaps.current/formal/scope`，保留模板和批次。逐项先判阻断，未试核列全原因和补法。否则列交接、跨日方向、原执行依据及人工核对提示。比较日期时只传唯一归属，另标日历版本及“计划未指定日历版本”。无稿或无项仍给候选自身诊断，不给可执行结论。不得调用 ORM、公开日历入口或 `next_workday`。
- [x] **Step 5** 跑 `roster_tests roster_report roster_items roster_calendar activation_current activation_baseline activation_comparison calendar_report`，全绿，确认 P-100 不带 M01 的班表行，原始外部待核仍为四项。
- [x] **Step 6** 提交 `roster_commit "Build a roster report without changing verified scope or formal gaps" roster_report.py tests/test_roster_report.py`。

### Task 8: 只读入口、换版及一致性读取（S01、S02、S12–S14、F5）

**Files:** 新建 `asset_plan_roster.py`、`tests/test_asset_plan_roster.py`、`tests/test_roster_races.py`。复用 [缺口入口](../../../apps/maintenance/asset_plan_activation_gaps.py) 与 [一致性读取](../../../apps/maintenance/activation_consistency.py)。

**Interfaces:**
- Consumes: `prepare_roster` → `analyze_roster`，可选日历 `calendar_input.prepare(candidate: Candidate) -> Prepared` → `calendar_coverage.summarize(data: Prepared) -> Coverage`，`read_plan_activation_gaps(asset_id: UUID) -> GapReport`，`build_roster_report`。
- Produces: `preflight_plan_roster(asset_id: UUID, *, roster: Roster, calendar: Candidate | None = None) -> RosterReport`。同模块导出 `Roster, ShiftRow, RosterReport` 和该函数。`Candidate` 仍由日历模块提供。

- [x] **Step 1** 在入口测试中使用 `ReadOnly, CalendarFixture, TestCase`，按顺序继承以复用 `tests/test_activation_service.py` 的 `counts()`、`assert_frozen(value)`。以 P-100 先查 2、3、2 版，第 3 版仅将第 21 行结束改为 03:00，再以相同版本号更正回 02:00。将两份输入用可变列表传入，查后清空并重查。另测外层形状错误时零业务 SQL，拒绝额外参数。

```python
def test_only_this_version_and_no_alias(self):
    assert two == again and two != three
    assert [r.lines[0].match.facts[0].relation for r in (two, three, again, corrected_three)] == ["end", "inside", "end", "end"]
    assert (len(two.coverage.timed.data.rows), two.lines[0].days.attributed.rows[0].number) == (2, 9)
    assert changed.coverage.counts == (0, 0) and changed.lines[0].days.natural.state == "missing"
    assert "计划未指定班表版本" in two.lines[0].item.notice
    self.assert_frozen(two)
def test_errors_and_no_override(self):
    assert invalid == unknown == "asset_not_found"
    assert empty.current.counts == (1, None, None) and empty.lines == () and empty.coverage.gaps
    for key in ("draft_number", "snapshot", "selected_rows", "verified", "force", "gaps"):
        with self.assertRaises(TypeError):
            read(pk, roster=r1(), **{key: True})
```

- [x] **Step 2** `read` 为入口别名。`invalid` 用 `str(pk)`，`unknown` 用 `uuid4()`，无稿用 `self.make_asset("B").pk`。给第 21 行加上错误行号时仍须有交接和归属。分别测无日历、附 C1 与日历容器类型错误。
- [x] **Step 3** 以全新 `ReadOnly, SimulationFixture, TestCase` 和 `ready()` 覆盖未模拟送审、待审、退回、模拟核对完成。待审状态下预检前后都验证 `self.maintain(number=1, expected_round=1)` 返回 `simulation_locked`。待审用 `receipt = submit_plan_review(pk, actor=self.actor, expected=prepare_plan_review(pk).expected)`。用 `decide_plan_review(pk, key=receipt.key, action="returned", actor=self.peer, note="请核对")` 解锁后再查，最后用 `self.maintain(TriggerChange(self.m, "save", dict(TIME, basis="补充依据")), number=1, expected_round=1)` 验证可编辑。模拟核对完成单用 `seed_round("checked")`。每次只包围预检捕获 SQL，前后另查完整缺口、`prepare_plan_review`、`plan_review_history`、原 `preflight_plan_calendar(pk, candidate=sample())` 与 `counts()`。
- [x] **Step 4** 在 `TestCase` 用 `CaptureQueriesContext(connection)` 对比同稿直接读一次缺口与入口实际 SQL。空表、两行、大量不相交行、有无 C1 分别测，另用任务 5 同一混合稿排除部分每班明细前后各与其当时的缺口成本比较。用 `wraps` 观察入口实际绑定的读取与日历准备函数。将捕获的 SQL 去首尾空白并转大写。持续变动按 `tests/test_asset_plan_calendar.py` 的 `test_errors_and_refresh` 在测试内接入真实 `activation_consistency._checked_gaps`，每次 `_read_once` 前改合成设备名并调用原函数。

```python
def test_read_only_in_every_state(self):
    assert before == after and result.current == before_gaps.current
    assert before_gaps.simulation.state == expected_state
    assert calls.call_count == 1 and calendar_prepares == calendar_summaries == 1
    assert len(sql) == direct_cost > 0
    assert all(q.startswith("SELECT ") and not re.search(r"FOR (NO KEY UPDATE|KEY SHARE|UPDATE|SHARE)\b", q) for q in sql)
    with self.assertNumQueries(0):
        self.assert_frozen(result)
        asdict(result)
def test_bounded_refresh(self):
    assert (code, attempts.call_count) == ("activation_gaps_changed", 2)
```

- [x] **Step 5** 按 [既有并发夹具](../../../apps/maintenance/tests/test_calendar_races.py) 新建 `RosterRaces(SimulationFixture, TransactionTestCase)`、`OuterRosterRaces`、`ManualRosterRaces`。基类仅在 PostgreSQL 执行，两个子类分别改为外层 `transaction.atomic()` 和手动关闭自动提交。各场景用 `tests/test_simulation_read_races.py` 的 `interleave(read, write, needle)`，每次均带 R1 与 C1。准备写操作的参数须在暂停前取好。

| 测试方法 | 触发 SELECT 的表名片段 | 独立连接写入 | 新读点 |
| --- | --- | --- | --- |
| `test_draft` | `maintenance_assetplanversion` | 初始第 1 稿，`self.save(self.choice, expected_number=1)` | 稿号 2 |
| `test_configuration` | `maintenance_inspectioncounter` | `ready()` 后 `self.inspect_save(TriggerChange(self.other_o, "save", dict(SHIFT, first_due=at(10,2))), number=1)` | 原首期越界变为 A 结束、归 9 日 |
| `test_template` | `maintenance_templatereview` | `ready()` 后 `self.replace_template()` | 须重选，无试核行 |
| `test_submission` | `maintenance_planreviewround` | `ready()` 后预取 `expected=prepare_plan_review(pk).expected`，执行 `submit_plan_review(pk, actor=self.actor, expected=expected)` | 未模拟送审 → 待审 |

- [x] **Step 6** 每次读仅用测试包装器捕获入口调用原函数返回的唯一 `GapReport`，构成 `(gaps, report)`，禁止另取稿。按默认隔离级别比较变更前、暂停中及重新查询的完整二元组。记录调用前和恢复前的自动提交模式与 `SHOW transaction_isolation`，手动事务在 `finally` 中回滚并恢复。四个测试共用以下断言，再各验上表新读点。单独送审允许报告投影相同。`check_views` 返回 `(before, fresh)` 给每个测试检查新旧值。

```python
def check_views(self, write, needle):
    assert before != fresh
    assert during == (before if self.mode == "standalone" else fresh)
    assert mode_before == mode_after and isolation_before == isolation_after
def test_submission(self):
    assert (before[0].simulation.state, fresh[0].simulation.state) == ("未模拟送审", "待审")
    assert fresh[1].current == fresh[0].current
```

- [x] **Step 7** 先跑 `roster_tests asset_plan_roster`。按文末启动和核验隔离实例，再跑 `roster_pg test apps.maintenance.tests.test_roster_races -v 2`。首轮应因入口尚未提供而失败，真实数据库连接错误和测试收集失败不算红灯。后续按行为分轮复跑，观察旧版泄漏、漏掉送审变动或多取稿等具体失败。
- [x] **Step 8** 在 `asset_plan_roster.py` 实现接口。先固定两份有序输入，再各分析一次。形状错误直接终止，内容错误保留诊断。随后只调用一次真实缺口查询，交任务 7 纯组装。无自建重试、二次读稿或跨调用缓存。跑 `roster_tests asset_plan_roster roster_report`，须全绿。
- [x] **Step 9** 跑 `roster_tests asset_plan_roster asset_plan_calendar activation_service activation_consistency`。无日历时准备和汇总次数均为零。保留已有只读路径直接通过的回归结果，任何新增失败先定位，再最小修正入口。
- [x] **Step 10** 跑 `roster_pg test apps.maintenance.tests.test_roster_races -v 2`，必须实际执行 4 × 3 = 12 项、无跳过。再跑下文双库专项。稳定的一次变更须返回完整旧读点或完整新读点，持续变更须原样传递刷新错误。任何混合、超时或跳过均需排查，禁止放宽断言。单独执行停机块。
- [x] **Step 11** 提交 `roster_commit "Expose one read-only roster preflight with consistent plan evidence" asset_plan_roster.py tests/test_asset_plan_roster.py tests/test_roster_races.py`。

## 双库专项、分支审查和最终验收

以下命令供实施使用。每轮只用新建的私有目录、Unix 套接字及合成测试库。启动、核验、测试、停机分块执行。任一步失败停止后续测试，已启动时仍须停机。不得改连默认端口或现有实例。

**启动**　预期看到 `server started`。

```sh
PG_BIN=/opt/homebrew/opt/postgresql@16/bin
P18_DIR=$(mktemp -d /private/tmp/tpm-p18-db.XXXXXXXX) &&
test -n "$P18_DIR" && test -d "$P18_DIR" &&
"$PG_BIN/initdb" -D "$P18_DIR/data" -U "$(id -un)" -A trust -E UTF8 --locale=C &&
"$PG_BIN/pg_ctl" -D "$P18_DIR/data" -l "$P18_DIR/server.log" -o "-h '' -k $P18_DIR -p 55598" -w start
```

**核验**　建空库，每次进入 Django 前确认库名、用户、私有目录、套接字和主版本。预期 `System check identified no issues`。

```sh
export DB_HOST="$P18_DIR" DB_PORT=55598 DB_USER="$(id -un)" DB_NAME=tpm_p18 DB_PASSWORD="" ALLOWED_HOSTS=testserver,example.test
roster_pg() {
  local actual
  test -n "$P18_DIR" && test "$DB_HOST" = "$P18_DIR" && test "$DB_PORT" = 55598 &&
    test "$DB_NAME" = tpm_p18 && test -S "$P18_DIR/.s.PGSQL.55598" || return 1
  actual=$("$PG_BIN/psql" -XAt -v ON_ERROR_STOP=1 -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -c "SELECT current_database(), current_user, current_setting('data_directory'), inet_server_addr() IS NULL, current_setting('server_version_num')::int / 10000") || return 1
  test "$actual" = "tpm_p18|$DB_USER|$P18_DIR/data|t|16" &&
    "$PY" manage.py "$@" --settings=config.settings
}
test -n "$P18_DIR" && test -S "$P18_DIR/.s.PGSQL.55598" &&
"$PG_BIN/createdb" -h "$P18_DIR" -p 55598 -U "$DB_USER" tpm_p18 &&
roster_pg check
```

**任务 8 双库专项**　SQLite 只允许跳过真实 PostgreSQL 并发，PostgreSQL 必须实际通过所有新增测试。

```sh
roster_tests roster_input roster_time roster_coverage roster_match roster_items roster_calendar roster_report asset_plan_roster roster_races &&
roster_pg test apps.maintenance.tests.test_{roster_input,roster_time,roster_coverage,roster_match,roster_items,roster_calendar,roster_report,asset_plan_roster,roster_races} -v 2
```

**停机**　每轮结束独立执行。确认 `server stopped`，PID 文件与套接字均已消失，记录实例目录和退出状态。

```sh
test -n "$P18_DIR" && test -d "$P18_DIR/data" &&
"$PG_BIN/pg_ctl" -D "$P18_DIR/data" -m fast -w stop &&
test ! -f "$P18_DIR/data/postmaster.pid" && test ! -S "$P18_DIR/.s.PGSQL.55598"
```

**八项完成后**

- [x] 核对 `git status -sb`、`git log --oneline 3b33a35..HEAD` 和 `git diff --stat 2a953ac HEAD`。请未参与实现的审查者对照设计 §1–§7、S01–S14、F1–F5 和既有缺口、日历服务复核全分支。重点复现同班多证、异常端点和只读并发。记录位置、输入、影响、严重度。
- [x] 每个确认的缺陷各补失败回归、最小修复、独立提交和复核。不得以历史测试数字代替当前验收。
- [x] 在修复后同一提交重新执行启动和核验块，运行下列全量检查，随后单独执行停机块。两库系统检查零问题、迁移均 `No changes detected`、发现用例一致、失败和错误均为零。记录两库总数、通过数、跳过名称与原因，按完整测试名核对无共同跳过。任何未验证项保持开放。

```sh
./scripts/codex-check && git diff --check 2a953ac HEAD &&
"$PY" manage.py check --settings=config.test_settings &&
"$PY" manage.py makemigrations --check --dry-run --settings=config.test_settings &&
roster_tests && roster_pg check &&
roster_pg makemigrations --check --dry-run && roster_pg test -v 2
```

- [x] 将实施提交、审查修复、双库证据、停机记录及未决风险写回本计划、`STATUS.md` 和 Task 12 待办。复跑 `./scripts/codex-check`、`git diff --check`，仅按路径提交记录。保留本地工作树，集成另行决定。

## 实施与验收记录

2026-12-21 用户批准 `ae7e033`，选择 A。在已有 `codex/task12-phase-eighteen` 独立工作树由同一实施者逐项执行，逐项本地提交，最后另请未参与实现的审查者复核整分支。仅使用合成资料。实施前 SQLite 实跑 1,200 项，通过 1,051，按库跳过 149。

### 逐项 TDD

各项先用真实输入写行为断言。新模块尚不存在时，在测试方法内先断言接口可用。出现预期失败后补最小实现，再通过行为回归和整理后的复跑。临时存在性断言随后移除。收集失败、夹具错误和跳过不计入红灯。

| 任务 | 观察到的失败与验证重点 | 任务结束时的 SQLite 回归 | 本地提交 |
| --- | --- | --- | --- |
| 1 | 5 例缺入口。保留原文、位置及坏字段，修改源列表不影响快照 | 12 通过 | `88bf6ba` |
| 2 | 6 例缺入口，后有 2 例归属不符。回拨两个同钟点差一小时，右端收班与首期越界分开 | 18 通过 | `57868fc` |
| 3 | 5 例缺入口，后有交叠、交接和同起止分组遗漏。长班的非相邻冲突也可追查 | 11 通过 | `79c495d` |
| 4 | 5 例缺入口，后有 2 例异常端点与接触判断失败。首期向班内移动一微秒重测 | 10 通过 | `1098489` |
| 5 | 9 例缺入口，后有 5 例选择范围错误。按明细保留同引用，核实厂家底层规则及损坏范围 | 36 通过 | `f6f3097` |
| 6 | 3 例缺入口，后有表头和时区不合格仍对照。两日证据各自独立 | 16 通过 | `17f1c29` |
| 7 | 12 例缺入口，后有 P-100 交接说明缺失。共用复核单独受损时另测未换模板路径 | 54 通过 | `34e4c2d` |
| 8 | SQLite 6 例及 PostgreSQL 并发 12 例缺入口。验证同次完整缺口证据、锁、只读查询和重查 | 80 项，67 通过，13 跳过 | `d0291b4` |

任务 8 的新增专项两库各发现 63 项。SQLite 通过 51 项，跳过 12 项 PostgreSQL 并发。PostgreSQL 16.15 全部通过。专用目录 `/private/tmp/tpm-p18-db.apFotujB` 的实例停机退出 0，PID 文件和套接字均已消失。

### 整分支独立审查与回归

独立审查范围为 `2a953ac..d0291b4`，含设计、计划与八项实现，共 22 个文件。审查者核对设计 §1–§7、S01–S14、F1–F5 及现有缺口与日历读取路径，独立复跑 SQLite 新增 63 项，结果与上表一致。另验 F3 的 6 种排列及 500 组合成区间的 11,000 次匹配。初评无严重问题，3 项重要、3 项次要，建议修复后再集成。

后三项分别导致整份报告无法生成、无法按计划完整遍历、可靠班次事实丢失。按实际影响提升为重要。以下六项在一次整改中各自先复现失败，再修复、复跑并独立提交。修复后由实施者复核回归和全量结果，未进行第二轮独立审查。无延期次要项。

| 提交 | 场景与定位 | 初评与复核 | 红灯表现与修复 | 失败后转绿的测试 | 相关回归通过数 |
| --- | --- | --- | --- | --- | --- |
| `adf3da4` | S10 · `roster_calendar._evidence` | 重要 | 9 日在日历界外且有两个原行时位置为空，工程师无法看出已有材料。按该日的越界问题找回全部原说法，自然日和归属日均不下工作结论。 | `test_outside_retains_all_and_only_the_relevant_day_sources` | 22 |
| `fc097f8` | S03、S04 · `roster_input._safe` | 重要 | 一端的 `tzinfo()` 取偏移抛 `NotImplementedError` 导致整表中断。仅隔离该端的取值错误，另一端和另一班的命中保留。 | `test_failed_offset_is_local_to_one_endpoint` | 17 |
| `2a6e4ff` | S05、S08 · `roster_match._unmatched` | 重要 | 越界 A 恰在首期结束，另一个后续 A 导致错误建议补班。按瞬间挑出涉及的越界位置，提示扩大覆盖，不裁剪、不归属。 | `test_later_shift_does_not_hide_an_outside_record_touching_due` | 23 |
| `d6d60b6` | S03、S13 · `roster_report._line` | 次要 → 重要 | 合法原行号 `10**4500` 触发整数转十进制异常，全部交接证据无法返回。保留原值与输入位置，无法展示时引导回查，不改解释器限制。 | `test_large_source_number_does_not_hide_handover` | 19 |
| `60f4408` | S04、S13 · `roster_input._safe` | 次要 → 重要 | 文件构造的 `ZoneInfo` 使整份 `asdict` 遍历抛 `PicklingError`。按端固定墙钟、偏移及已有名称，用合成 TZif 验证文件关闭后仍可复制。 | `test_file_zone_can_be_copied_without_reopening_the_source` | 37 |
| `dc2f8b9` | S04、S05、S08 · `roster_time._range_state`、`roster_match._unmatched` | 次要 → 重要 | 哈瓦那午夜回拨使 3 日的正常班被判无法定位。复现后确认独立交接事实也会丢失。仅在各可能边界下都可靠时采信，需依赖边界的行提示核实，不推断整期空档。另测阿皮亚跳日、极值及右界歧义。 | `test_only_inferences_depending_on_uncertain_midnight_stop`、`test_unresolved_edge_is_not_a_missing_or_broken_shift` | 32 |

修复后另外用独立逐对比较方法核对 600 份合成班表，14,400 个覆盖判断及 28,800 个引用与时点组合全部一致。

### 审查范围与剩余风险

- 现场时区、班表及跨夜依据未验真 — 合成案例只验证算法，保留人工待核 — 误作真值会把错误日期带入决策。
- 审批、生效、排程、派工、页面和对外 API 仍在范围外 — 只读预检不给执行资格 — 误当授权会绕过正式校验。
- 文档按计划在验收后更新 — 以本次实施和验收记录替换待确认状态 — 未同步会导致后续人员按旧阶段接手。
- 审查者未独立运行 PostgreSQL — 由实施方在隔离实例重新执行真实并发和双库全量 — 若读点或隔离判断有误，可能漏检并发混读。

### 双库全量验收

2026-12-21 在同一干净功能提交 `dc2f8b9` 上执行，后续仅更新计划、状态和待办。两个后端的 `manage.py check` 均报告零问题，`makemigrations --check --dry-run` 均返回 `No changes detected`。两次全量测试退出码均为 0。

| 后端 | 发现 | 通过 | 跳过 | 失败 / 错误 | 耗时 | 新增通过 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 内存 SQLite | 1,270 | 1,109 | 161 | 0 / 0 | 84.109 秒 | 58 / 70 |
| 隔离 PostgreSQL 16.15 | 1,270 | 1,269 | 1 | 0 / 0 | 171.899 秒 | 70 / 70 |

- 从两份 `-v 2` 日志按完整测试名逐项对照，各有 1,270 个不同名称，两集合相同且都包含基线 1,200 项。共同跳过 0 项。SQLite 仅跳过 PostgreSQL 专项，新增跳过恰为 12 个并发用例。PostgreSQL 仅跳过 SQLite 数据库类型保护测试。下附完整清单。
- 12 个并发测试覆盖新稿、点检参数、模板替换与单独送审，分别在独立读取、外层事务与手动事务下运行。单独送审时还核对同次缺口报告由未模拟送审变为待审，防止仅凭班表输出相同就断言一致。
- 专用实例 `/private/tmp/tpm-p18-db.RVvDQ8Mq` 仅监听私有 Unix 套接字，运行前校验 `tpm_p18`、当前用户、数据目录、套接字和主版本。Django 创建并销毁 `test_tpm_p18`。另行停机退出 0，复核两次验收的 PID 文件及套接字均不存在。未连接业务库。
- `./scripts/codex-check`、`git diff --check 2a953ac HEAD` 和记录变更检查通过。功能差异为 8 个生产模块、1 个夹具和 9 个测试模块，既有日历服务、依赖和迁移均未改动。保留原工作区和本地独立分支，未推送、未开 PR、未合并。
- P-100 第 3 稿 O01 在 2027-01-10 02:00 +08:00 同时看到 A 收班与 B 开班。C1 的 10 日缺行，A 依样例乙第 4 条归 9 日，C1 当日位置 2、原行 9 为调休上班。仍保留四项外部待核。执行依据“班末”保持原文，不能凭此认定已核准或可派工。

<details>
<summary>按后端和原因展开全部 162 条跳过记录</summary>

**PostgreSQL · 1 项**　skipped 'SQLite vendor guard coverage'

```text
apps.assets.tests.test_controlled_asset_import_apply.ControlledAssetImportGateTests.test_apply_rejects_sqlite_without_bypassing_vendor_guard
```

**SQLite · 3 项**　skipped 'PostgreSQL concurrency coverage'

```text
apps.assets.tests.test_controlled_asset_import_postgresql.ControlledAssetImportPostgreSQLTests.test_concurrent_same_plan_serializes_to_one_commit
apps.assets.tests.test_controlled_asset_import_postgresql.ControlledAssetImportPostgreSQLTests.test_real_apply_command_commits_synthetic_plan
apps.assets.tests.test_controlled_asset_import_postgresql.ControlledAssetImportPostgreSQLTests.test_unrelated_writer_waits_for_import_lock_then_succeeds
```

**SQLite · 14 项**　skipped 'PostgreSQL concurrency'

```text
apps.maintenance.tests.test_asset_plan_selection_races.SelectionRaces.test_comparison_replaced_before_final_check
apps.maintenance.tests.test_asset_plan_selection_races.SelectionRaces.test_selected_replaced_before_final_check
apps.maintenance.tests.test_catalog_adjudication_races.AdjudicationRaces.test_finding_vs_engineering
apps.maintenance.tests.test_catalog_adjudication_races.AdjudicationRaces.test_first_approval_race
apps.maintenance.tests.test_catalog_adjudication_races.AdjudicationRaces.test_opposite_findings
apps.maintenance.tests.test_catalog_reviews.ConcurrentReviewTests.test_competing_business_decisions
apps.maintenance.tests.test_catalog_reviews.ConcurrentReviewTests.test_concurrent_workers_bound_database_waits
apps.maintenance.tests.test_catalog_reviews.ConcurrentReviewTests.test_double_submission
apps.maintenance.tests.test_catalog_versions.ConcurrentRegistrationTests.test_concurrent_registration
apps.maintenance.tests.test_template_review_races.TemplateReviewRaces.test_approve_vs_reject
apps.maintenance.tests.test_template_review_races.TemplateReviewRaces.test_duplicate_approval
apps.maintenance.tests.test_template_review_races.TemplateReviewRaces.test_submit_vs_edit
apps.maintenance.tests.test_template_version_races.TemplateRevisionRaces.test_different_content
apps.maintenance.tests.test_template_version_races.TemplateRevisionRaces.test_same_content
```

**SQLite · 9 项**　skipped 'PostgreSQL concurrent calendar preflight'

```text
apps.maintenance.tests.test_calendar_races.CalendarRaces.test_current_template_changes
apps.maintenance.tests.test_calendar_races.CalendarRaces.test_new_draft
apps.maintenance.tests.test_calendar_races.CalendarRaces.test_transaction_views
apps.maintenance.tests.test_calendar_races.ManualCalendarRaces.test_current_template_changes
apps.maintenance.tests.test_calendar_races.ManualCalendarRaces.test_new_draft
apps.maintenance.tests.test_calendar_races.ManualCalendarRaces.test_transaction_views
apps.maintenance.tests.test_calendar_races.OuterCalendarRaces.test_current_template_changes
apps.maintenance.tests.test_calendar_races.OuterCalendarRaces.test_new_draft
apps.maintenance.tests.test_calendar_races.OuterCalendarRaces.test_transaction_views
```

**SQLite · 61 项**　skipped 'PostgreSQL concurrent commits'

```text
apps.maintenance.tests.test_activation_races.GapRaces.test_decision
apps.maintenance.tests.test_activation_races.GapRaces.test_draft
apps.maintenance.tests.test_activation_races.GapRaces.test_edit
apps.maintenance.tests.test_activation_races.GapRaces.test_removed_template
apps.maintenance.tests.test_activation_races.GapRaces.test_submit
apps.maintenance.tests.test_activation_races.ManualGapRaces.test_decision
apps.maintenance.tests.test_activation_races.ManualGapRaces.test_draft
apps.maintenance.tests.test_activation_races.ManualGapRaces.test_edit
apps.maintenance.tests.test_activation_races.ManualGapRaces.test_removed_template
apps.maintenance.tests.test_activation_races.ManualGapRaces.test_submit
apps.maintenance.tests.test_activation_races.OuterGapRaces.test_decision
apps.maintenance.tests.test_activation_races.OuterGapRaces.test_draft
apps.maintenance.tests.test_activation_races.OuterGapRaces.test_edit
apps.maintenance.tests.test_activation_races.OuterGapRaces.test_removed_template
apps.maintenance.tests.test_activation_races.OuterGapRaces.test_submit
apps.maintenance.tests.test_inspection_races.InspectionRaceTests.test_different_roles
apps.maintenance.tests.test_inspection_races.InspectionRaceTests.test_draft_first
apps.maintenance.tests.test_inspection_races.InspectionRaceTests.test_enclosing_transaction
apps.maintenance.tests.test_inspection_races.InspectionRaceTests.test_replacement_first
apps.maintenance.tests.test_inspection_races.InspectionRaceTests.test_same_number
apps.maintenance.tests.test_inspection_races.InspectionRaceTests.test_snapshot
apps.maintenance.tests.test_inspection_races.InspectionRaceTests.test_stale_writer
apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_business_approval
apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_change_code
apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_configuration
apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_exemption
apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_first_draft
apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_inspection
apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_manual_transaction
apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_new_code
apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_replacement
apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_resubmission
apps.maintenance.tests.test_legacy_races.OuterTransactionTests.test_review
apps.maintenance.tests.test_legacy_races.SnapshotTests.test_business_approval
apps.maintenance.tests.test_legacy_races.SnapshotTests.test_change_code
apps.maintenance.tests.test_legacy_races.SnapshotTests.test_configuration
apps.maintenance.tests.test_legacy_races.SnapshotTests.test_exemption
apps.maintenance.tests.test_legacy_races.SnapshotTests.test_first_draft
apps.maintenance.tests.test_legacy_races.SnapshotTests.test_inspection
apps.maintenance.tests.test_legacy_races.SnapshotTests.test_new_code
apps.maintenance.tests.test_legacy_races.SnapshotTests.test_replacement
apps.maintenance.tests.test_legacy_races.SnapshotTests.test_resubmission
apps.maintenance.tests.test_legacy_races.SnapshotTests.test_review
apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_configuration
apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_exemption
apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_manual_transaction_keeps_ownership
apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_new_selection_during_first_read
apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_outer_read_committed_retries
apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_repeatable_read
apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_replacement
apps.maintenance.tests.test_readiness_races.ConcurrentReadTests.test_review
apps.maintenance.tests.test_simulation_read_races.OuterReadRaces.test_decision
apps.maintenance.tests.test_simulation_read_races.OuterReadRaces.test_new_selection
apps.maintenance.tests.test_simulation_read_races.OuterReadRaces.test_removed_template
apps.maintenance.tests.test_simulation_read_races.OuterReadRaces.test_rename
apps.maintenance.tests.test_simulation_read_races.OuterReadRaces.test_submit
apps.maintenance.tests.test_simulation_read_races.ReadRaces.test_decision
apps.maintenance.tests.test_simulation_read_races.ReadRaces.test_new_selection
apps.maintenance.tests.test_simulation_read_races.ReadRaces.test_removed_template
apps.maintenance.tests.test_simulation_read_races.ReadRaces.test_rename
apps.maintenance.tests.test_simulation_read_races.ReadRaces.test_submit
```

**SQLite · 12 项**　skipped 'PostgreSQL concurrent roster preflight'

```text
apps.maintenance.tests.test_roster_races.ManualRosterRaces.test_configuration
apps.maintenance.tests.test_roster_races.ManualRosterRaces.test_draft
apps.maintenance.tests.test_roster_races.ManualRosterRaces.test_submission
apps.maintenance.tests.test_roster_races.ManualRosterRaces.test_template
apps.maintenance.tests.test_roster_races.OuterRosterRaces.test_configuration
apps.maintenance.tests.test_roster_races.OuterRosterRaces.test_draft
apps.maintenance.tests.test_roster_races.OuterRosterRaces.test_submission
apps.maintenance.tests.test_roster_races.OuterRosterRaces.test_template
apps.maintenance.tests.test_roster_races.RosterRaces.test_configuration
apps.maintenance.tests.test_roster_races.RosterRaces.test_draft
apps.maintenance.tests.test_roster_races.RosterRaces.test_submission
apps.maintenance.tests.test_roster_races.RosterRaces.test_template
```

**SQLite · 1 项**　skipped 'PostgreSQL constraint identity'

```text
apps.assets.tests.test_asset_approval_import_run.AssetApprovalImportRunImmutabilityTests.test_raw_inserts_hit_the_named_constraints_not_a_missing_timestamp
```

**SQLite · 1 项**　skipped 'PostgreSQL row locking'

```text
apps.assets.tests.test_views.ConcurrentAssetEditTests.test_only_one_editor_can_commit_the_same_version
```

**SQLite · 55 项**　skipped 'PostgreSQL row locks'

```text
apps.maintenance.tests.test_asset_plan_applicability_races.ApplicabilityRaceTests.test_approval_wins_before_review
apps.maintenance.tests.test_asset_plan_applicability_races.ApplicabilityRaceTests.test_concurrent_different_items_share_one_revision
apps.maintenance.tests.test_asset_plan_applicability_races.ApplicabilityRaceTests.test_concurrent_first_reviews
apps.maintenance.tests.test_asset_plan_applicability_races.ApplicabilityRaceTests.test_new_draft_first_rejects_old_review
apps.maintenance.tests.test_asset_plan_applicability_races.ApplicabilityRaceTests.test_review_first_stays_on_previous_draft
apps.maintenance.tests.test_asset_plan_applicability_races.ApplicabilityRaceTests.test_review_wins_before_approval
apps.maintenance.tests.test_asset_plan_draft_races.DraftRaceTests.test_approval_wins_before_save
apps.maintenance.tests.test_asset_plan_draft_races.DraftRaceTests.test_concurrent_first_saves
apps.maintenance.tests.test_asset_plan_draft_races.DraftRaceTests.test_concurrent_revisions
apps.maintenance.tests.test_asset_plan_draft_races.DraftRaceTests.test_opposite_template_orders_on_separate_assets
apps.maintenance.tests.test_asset_plan_draft_races.DraftRaceTests.test_removed_template_is_locked_until_revision_commit
apps.maintenance.tests.test_asset_plan_draft_races.DraftRaceTests.test_save_wins_before_approval
apps.maintenance.tests.test_exemption_races.RaceTests.test_account_deleted_before_lock
apps.maintenance.tests.test_exemption_races.RaceTests.test_approval_after_record
apps.maintenance.tests.test_exemption_races.RaceTests.test_approval_race
apps.maintenance.tests.test_exemption_races.RaceTests.test_correct_withdraw
apps.maintenance.tests.test_exemption_races.RaceTests.test_draft_after_record
apps.maintenance.tests.test_exemption_races.RaceTests.test_draft_race
apps.maintenance.tests.test_exemption_races.RaceTests.test_first_save
apps.maintenance.tests.test_exemption_races.RaceTests.test_maintenance_after_record
apps.maintenance.tests.test_exemption_races.RaceTests.test_maintenance_race
apps.maintenance.tests.test_exemption_races.RaceTests.test_operator_after_record
apps.maintenance.tests.test_exemption_races.RaceTests.test_operator_race
apps.maintenance.tests.test_simulation_write_races.DecisionRaces.test_checked_first
apps.maintenance.tests.test_simulation_write_races.DecisionRaces.test_decision_race
apps.maintenance.tests.test_simulation_write_races.DecisionRaces.test_disable_after_checked
apps.maintenance.tests.test_simulation_write_races.DecisionRaces.test_disable_after_return
apps.maintenance.tests.test_simulation_write_races.DecisionRaces.test_disable_before_checked
apps.maintenance.tests.test_simulation_write_races.DecisionRaces.test_disable_before_return
apps.maintenance.tests.test_simulation_write_races.DecisionRaces.test_replace_first
apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_disable_after
apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_disable_first
apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_editor_waits_draft
apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_editor_waits_exemption
apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_editor_waits_inspection
apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_editor_waits_maintenance
apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_editor_waits_review
apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_replace_after
apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_replace_first
apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_submit_waits_draft
apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_submit_waits_exemption
apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_submit_waits_inspection
apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_submit_waits_maintenance
apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_submit_waits_review
apps.maintenance.tests.test_simulation_write_races.SubmitRaces.test_two_submitters
apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_disable_actor_race
apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_disable_after_save
apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_disjoint_items_share_counter
apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_new_draft_after_save
apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_new_draft_race
apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_read_during_commit
apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_review_after_save
apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_review_race
apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_template_approval_after_save
apps.maintenance.tests.test_trigger_races.TriggerRaceTests.test_template_approval_race
```

**SQLite · 1 项**　skipped 'PostgreSQL snapshot settings'

```text
apps.maintenance.tests.test_activation_consistency.TransactionTests.test_standalone_postgres
```

**SQLite · 4 项**　skipped 'PostgreSQL transaction coverage'

```text
apps.assets.tests.test_controlled_asset_import_apply.ControlledAssetImportTransactionTests.test_apply_creates_exact_assets_snapshots_and_run
apps.assets.tests.test_controlled_asset_import_apply.ControlledAssetImportTransactionTests.test_apply_rejects_an_outer_transaction
apps.assets.tests.test_controlled_asset_import_apply.ControlledAssetImportTransactionTests.test_apply_rolls_back_at_each_write_boundary
apps.assets.tests.test_controlled_asset_import_apply.ControlledAssetImportTransactionTests.test_object_preparation_does_not_query_the_default_alias
```

</details>
