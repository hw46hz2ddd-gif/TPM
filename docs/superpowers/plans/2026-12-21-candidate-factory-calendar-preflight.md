# 第十七阶段 · 候选工厂日历只读预检 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 工程师给出一台设备和一版逐日清单，能追查全期缺日、重复与冲突，逐项查看首期记录及有依据的维护参考工作日。

**Architecture:** 先把候选资料固定为不可变值，在内存中按日期归组。用一次现有缺口查询取得最新稿，只对可核实的日历依赖匹配和换算。候选问题、项目试核与正式缺口分列。

**Tech Stack:** 现有 Python 3.12、Django 5.2、`datetime`、`zoneinfo`、Django 测试框架、内存 SQLite 和隔离 PostgreSQL 16，无新依赖。

**Spec:** Task 12 [已审定设计](../specs/2026-12-21-candidate-factory-calendar-preflight-design.md)（`73d3ee1`，批准记录 `a6b71f3`）。先通读设计和本计划。**用户已批准计划。七项实施、整分支独立审查及双库验收已完成。** [实施与验收记录](#实施与验收记录)

## Global Constraints

- 每次由工程师明确选一版。按项目说明试核版本和计划未指定版本，不自动挑最新版、不绑定、不保存日历。
- 一台设备、最新稿、一次公开读取。只传 UUID 和候选清单。原稿、送审锁、历史、待核、正式条件和工单不变。未批准、未生效、不可派工。
- 全期列出漏日、冲突，重复行可追查。整份与各项目分别判断。不得用周一至周五补空白，不能从班名推断排班或跨夜归属。
- 保留首期原时点，按候选时区换算，列出两地时间，跨日醒目标记。没有有效时区就停止日期判断。
- 仅维护日历分支可提示下一工作日。只给日期，不生成新的截止时刻、执行窗口或工单。不能越过第一处不确定记录。
- 不增加生产依赖、表、迁移、页面、对外 API 或文件解析器。不写库、不锁业务行、不访问外部系统，不向业务日志、缓存或文件写入清单。只用合成资料。
- 在 `codex/task12-phase-seventeen` 工作树实施。保留原工作区及已有分支。计划不含推送、PR、合并或真实资料操作。

## Review Focus

- F1 同日第 3 行才与前两行矛盾，且原行号相同。保留三个输入位置，以冲突计一天（任务 2）。
- F2 把 `datetime` 当纯日期、把 1 当调休标志、把 True 当行号会制造伪证。逐字段拒绝，其他行可查（任务 1）。
- F3 两个瞬间在夏令时回拨时同为 01:30。保留不同偏移，不能靠本地时间相等判断证据相同（任务 3）。
- F4 休息日紧贴 `date.max`，范围外恰有工作日或无更大日期。明确覆盖结束，不溢出、不借用（任务 4）。
- F5 同一版本名再次提交不同清单。不得复用上次结果，调用方事后改原行列表也不能改变旧报告（任务 7）。

---

## 验收索引

| 场景 | 任务 | 可核对结果 |
| --- | --- | --- |
| C01 | 2、6、7 | 五天可用 3、缺 1、冲突 1。M01 参考 9 日，O01 跨到 10 日缺行，仍有四项待核 |
| C02 | 5、7 | 2 → 3 → 2 版互不影响，逐项声明版本，引用逐字匹配 |
| C03 | 1、2、6 | 坏表头不套用，覆盖未知与空表全缺分开 |
| C04 | 2 | 闰日、边界、无效或越界行、连续缺日及分类守恒 |
| C05 | 1、2、4 | 重复、冲突和依据不足可追查且停止推算 |
| C06 | 1、2 | 显式工作状态及调休凭证，拒绝类型混淆 |
| C07 | 3、6 | 同一瞬间，跨日方向、午夜、回拨、无效时区及溢出 |
| C08 | 4、6 | 仅沿连续可用路径找到下一工作日 |
| C09 | 3、5、6 | 引用与首期缺失、界内外及其他缺项独立 |
| C10 | 5、6 | 每班、点检、厂家、双触发、状态和运行量各守边界 |
| C11 | 5、7 | 未知设备、无稿、无依赖、重确认和重选分开 |
| C12 | 5、6 | 可信侧独立，历史损坏不污染当前稿 |
| C13 | 6、7 | 四种送审状态下无写入、行锁、授权或延迟查询 |
| C14 | 7 | 单一读点或刷新，三种事务方式、查询数不随试核项数增加 |

## 文件地图与测试约定

以下路径相对 `apps/maintenance/`，均为新增文件。每项同名测试位于 `tests/test_<模块名>.py`，特殊文件在任务中列出。只读复用第十六阶段，不改已有业务代码。

| 任务 | 模块 | 责任 |
| --- | --- | --- |
| 1 | `calendar_input.py`、`tests/calendar_fixtures.py` | 固定来源和输入诊断，共用合成样例 |
| 2 | `calendar_coverage.py` | 逐日证据、缺日区间与计数 |
| 3、4 | `calendar_dates.py` | 分别实现时区定位和连续工作日查找 |
| 5 | `calendar_items.py` | 选取当前依赖与匹配引用 |
| 6 | `calendar_report.py` | 用已读取的事实组装报告 |
| 7 | `asset_plan_calendar.py`、`tests/test_calendar_races.py` | 唯一内部查询及事务证明 |

每项先写第一个失败用例，看到预期红灯后只实现该行为，再逐例循环。新模块缺失只作为首例红灯，后续要看到具体断言失败。若复用的既有能力已经满足断言，记录为回归保护，不为制造红灯改坏旧代码。每次绿灯后整理并复跑。代码块列出测试方法和关键断言，局部量由各步说明的输入、夹具及被测函数产生。未标数据库的测试用 `SimpleTestCase`，需现有稿用 `TestCase`，真实并发用 `TransactionTestCase`。结果使用冻结数据类、元组和不可变标量。

### 执行环境

从第十七阶段工作树根目录 `/Users/louiswang/.codex/worktrees/task12-phase-seventeen/TPM` 运行。先读 `AGENTS.md`、`CONTEXT.md`、`STATUS.md`。每个终端加载以下 zsh 函数，参数是去掉 `test_` 的模块名，可接 `.类名.方法名`。无参数运行全量。提交只包含列出的文件。

```sh
export PY=/Users/louiswang/Maintenance/TPM/.venv/bin/python DEBUG=true PYTHONDONTWRITEBYTECODE=1
calendar_tests() {
  local part
  local -a labels
  labels=()
  for part in "$@"; do labels+=("apps.maintenance.tests.test_$part"); done
  "$PY" manage.py test --settings=config.test_settings -v 2 "${labels[@]}"
}
calendar_commit() {
  local message="$1" file
  shift
  local -a files
  files=()
  for file in "$@"; do files+=("apps/maintenance/$file"); done
  git add -- "${files[@]}" && git diff --cached --check -- "${files[@]}" &&
  git commit -m "$message" -- "${files[@]}"
}
git status -sb
git rev-parse --show-toplevel
./scripts/codex-check && calendar_tests
```

计划编写时 `a6b71f3` 的 SQLite 全量基线为 1,153 项，1,013 通过、140 项 PostgreSQL 专项跳过。实施时保留实际日志和跳过原因。不能把历史结果当成新功能验收。

<details>
<summary>任务 7 与最终验收使用的 PostgreSQL 16 隔离命令</summary>

同一终端分块运行。遇错停下排查，已启动则执行停机块。每轮只用新目录和私有套接字。

**启动**。输出应含 `server started`。

```sh
PG_BIN=/opt/homebrew/opt/postgresql@16/bin
P17_DIR=$(mktemp -d /private/tmp/tpm-p17-db.XXXXXXXX) &&
test -d "$P17_DIR" && test -n "$P17_DIR" &&
"$PG_BIN/initdb" -D "$P17_DIR/data" -U "$(id -un)" -A trust -E UTF8 --locale=C &&
"$PG_BIN/pg_ctl" -D "$P17_DIR/data" -l "$P17_DIR/server.log" -o "-h '' -k $P17_DIR -p 55597" -w start
```

**建空库和核验**。每次 Django 访问前重新确认库名、用户、目录、Unix 连接和主版本。失败不运行 Django。

```sh
export DB_HOST="$P17_DIR" DB_PORT=55597 DB_USER="$(id -un)" DB_NAME=tpm_p17 DB_PASSWORD="" ALLOWED_HOSTS=testserver,example.test
calendar_pg() {
  local actual
  test -n "$P17_DIR" && test "$DB_HOST" = "$P17_DIR" && test -S "$DB_HOST/.s.PGSQL.$DB_PORT" || return 1
  actual=$("$PG_BIN/psql" -XAt -v ON_ERROR_STOP=1 -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -c "SELECT current_database(), current_user, current_setting('data_directory'), inet_server_addr() IS NULL, current_setting('server_version_num')::int / 10000") || return 1
  test "$actual" = "tpm_p17|$DB_USER|$P17_DIR/data|t|16" &&
  "$PY" manage.py "$@" --settings=config.settings
}
test -n "$P17_DIR" && test -S "$P17_DIR/.s.PGSQL.55597" &&
"$PG_BIN/createdb" -h "$P17_DIR" -p 55597 -U "$DB_USER" tpm_p17 &&
calendar_pg check
```

**最终全量**。系统检查零问题、迁移无变化、两库发现数相同，失败和错误均为零。逐例核对新增测试与两库跳过交集，不能有同一项两库都没跑。

```sh
./scripts/codex-check && git diff --check 78f999f HEAD &&
"$PY" manage.py check --settings=config.test_settings &&
"$PY" manage.py makemigrations --check --dry-run --settings=config.test_settings &&
calendar_tests && calendar_pg check &&
calendar_pg makemigrations --check --dry-run && calendar_pg test -v 2
```

**停机**。每次用完单独运行，确认 `server stopped` 且末两项检查成功。

```sh
test -n "$P17_DIR" && test -S "$P17_DIR/.s.PGSQL.55597" &&
"$PG_BIN/pg_ctl" -D "$P17_DIR/data" -m fast -w stop &&
test ! -f "$P17_DIR/data/postmaster.pid" && test ! -S "$P17_DIR/.s.PGSQL.55597"
```

</details>

### Task 1: 固定逐日清单并精确定位输入问题（C03、C05、C06、F2）

**Files:** 新建 `calendar_input.py`、`tests/calendar_fixtures.py`、`tests/test_calendar_input.py`。

**Interfaces:**
- Consumes: 本模块定义 `Candidate(ref, version, source, zone, start, end, rows)` 和 `DayRow(day, work, adjusted, evidence=None, sheet=None, number=None)`。表头前四项为文本，起止与日为纯 `date`，工作与调休为严格布尔值。行容器限 list 或 tuple，重复行必须保留。
- Produces: `prepare(candidate: Candidate) -> Prepared`。返回 `header`、`rows`、`issues`。表头含可呈现原值、同名清洗字段、`valid` 和 `range_valid`。行含 `position`、原值副本、同名可用字段和问题。不可用标量留空。问题为 `Issue(position, field, code, reason, advice)`，表头位置为 None。

- [x] **Step 1** 在夹具定义 `sample() -> Candidate`，照设计 §1 抄入五行、原行号 8–12、来源“样例通知甲”、版本文本“3”，调休两行用“通知甲第 1 条”。定义 `jan(n: int) -> date` 表示 2027 年 1 月。用 `dataclasses.replace` 分别替换字段。

```python
def test_preserve_positions_and_source(self):
    assert [(r.position, r.number) for r in prepared.rows] == list(enumerate(range(8, 13), 1))
    assert prepared.header.version == "03" and prepared.header.ref == "C1"  # 输入 "03"、" C1 "
def test_bad_header(self):
    assert not bad.header.valid and bad.header.range_valid  # 分别缺身份字段，或时区不存在
    assert not reversed_dates.header.range_valid
    with self.assertRaises(TypeError):
        prepare(mapping_rows)
def test_strict_row_types(self):
    assert invalid_fields == {"day", "work", "adjusted", "number"}  # datetime、1、0、True
    assert valid_neighbor.work is True and valid_neighbor.adjusted is False
def test_opaque_source_and_single_day(self):
    assert single.header.valid and single.header.source == "=1+1"
    assert [r.position for r in single.rows] == [1, 2]  # 同一原行号
def test_adjustment_requires_evidence(self):
    assert blank_basis == [(1, "evidence"), (2, "evidence")]  # 调休上班、放假各缺依据
    assert ordinary_rest.issues == () and ordinary_weekend_work.issues == ()
```

- [x] **Step 2** 运行 `calendar_tests calendar_input`，确认因缺 `prepare` 或对应字段诊断而红灯。
- [x] **Step 3** 实现 `calendar_input.py` 的上述接口。按设计 §3 去首尾空白、拒绝空字符，不解析公式、路径或链接。版本不转数字，时区用 `ZoneInfo` 核验。错误候选或容器抛 TypeError，坏行保留位置、拒绝不安全对象引用且继续。原行号可缺，提供时须正整数。原行号重复不合并，文本“=1+1”原样留存，单日范围有效。
- [x] **Step 4** 运行 `calendar_tests calendar_input`，全部通过，`SimpleTestCase` 不允许数据库访问。
- [x] **Step 5** 独立提交。

```sh
calendar_commit "Validate and freeze candidate calendar evidence" calendar_input.py tests/calendar_fixtures.py tests/test_calendar_input.py
```

### Task 2: 建立日期索引和完整覆盖诊断（C01、C03–C06、F1）

**Files:** 新建 `calendar_coverage.py`、`tests/test_calendar_coverage.py`。

**Interfaces:**
- Consumes: `prepare(candidate: Candidate) -> Prepared`、`sample()`、`jan(n)`。
- Produces: `summarize(data: Prepared) -> Coverage`，含 `data, status, days, missing, counts, issues`。日期组 `Day(day, state, positions, work)`，仅可用时 work 有值。缺日段 `Span(start, end, count)`。计数依次为应有、可用、缺日、冲突、资料不足、重复待核。提供 `Coverage.at(day: date) -> Day`，缺日、越界、范围未知分别返回 missing、outside、unknown。

- [x] **Step 1** 在 `tests/test_calendar_coverage.py` 写日期组测试，覆盖输入逆序、三行重复后冲突、相同状态不同依据、范围外和无法定日的行。

```python
def test_five_days(self):
    assert report.counts == (5, 3, 1, 1, 0, 0) and report.status == "资料不完整"
    assert report.at(jan(11)).positions == (3, 4) and report.at(jan(10)).state == "missing"
def test_group_precedence(self):
    assert (triple.state, triple.positions, triple.work) == ("conflict", (1, 2, 3), None)
    assert states == ("duplicate", "insufficient", "conflict")  # 同事实、缺一份依据、两份不同依据
def test_range_and_missing(self):
    assert empty.missing == (Span(jan(8), jan(12), 5),)
    assert invalid.counts is None and invalid.at(jan(9)).state == "unknown"
    assert invalid.status == "资料不完整" and "覆盖期无法确定" in reasons
    assert leap.counts == (3, 2, 1, 0, 0, 0)  # 2028-02-28 至 03-01，缺闰日
def test_sparse_and_complete(self):
    assert len(full_range_empty.missing) == 1  # date.min 至 date.max
    assert year_turn.status == "本次逐日资料齐全，正式日历仍待核"  # 逆序跨年两天
    assert year_turn.counts == (2, 2, 0, 0, 0, 0)
def test_bad_rows_do_not_fill_holes(self):
    assert (invalid_positions, outside_positions) == ((2,), (4,))  # 第 1、3 行在范围内
    assert single.counts == (1, 0, 1, 0, 0, 0)  # 另用单日表，唯一应有日没有记录
```

- [x] **Step 2** 运行 `calendar_tests calendar_coverage`，确认缺 `summarize`，再逐项看到分类或计数断言失败。
- [x] **Step 3** 在 `calendar_coverage.py` 实现接口。每组先比所有可读的工作、调休和非空调休依据，再看缺陷、重复、唯一可用。附注和出处不作冲突键。日期有效但有行问题按资料不足处理，已知矛盾优先。日期组用 usable、conflict、insufficient、duplicate 区分，保存全组输入位置，关联行问题须有原因和补正办法。按日期和输入位置排序，无法定日的另列。以日期序号差压缩首尾和中间缺段，二分查找，范围无效仍列同日冲突。无效表头、越界或坏行均不能报齐全。
- [x] **Step 4** 运行 `calendar_tests calendar_input calendar_coverage`，全部通过。每个有效范围断言 `sum(counts[1:]) == counts[0]`。
- [x] **Step 5** 独立提交。

```sh
calendar_commit "Report complete daily coverage, conflicts and missing spans" calendar_coverage.py tests/test_calendar_coverage.py
```

### Task 3: 保留首期瞬间并定位候选当地日（C07、C09、F3）

**Files:** 新建 `calendar_dates.py`、`tests/test_calendar_dates.py`。

**Interfaces:**
- Consumes: `summarize(data: Prepared) -> Coverage`、`Coverage.at(day: date) -> Day`。测试沿用 `summarize(prepare(sample()))`。
- Produces: `locate(coverage: Coverage, first_due: datetime | None) -> FirstDay`，返回 `original, local, day, day_delta, reason`。前两者为保留偏移的时点，day 为 Day 或 None，day_delta 为当地日期减原日期的天数或 None。

- [x] **Step 1** 写跨日与边界断言。正向用 1 月 8 日 18:00 UTC，反向用 9 日 02:00 +08:00 对 UTC。回拨用 2026-11-01 05:30 和 06:30 UTC 转 `America/New_York`，令覆盖包含该日。

```python
def test_both_directions_and_midnight(self):
    assert east.local.isoformat() == "2027-01-09T02:00:00+08:00" and east.day_delta == 1
    assert west.day.day == jan(8) and west.day_delta == -1
    assert midnight.day.day == jan(9)  # 8 日 16:00 UTC
def test_fold(self):
    assert [p.local.strftime("%H:%M %z") for p in repeated] == ["01:30 -0400", "01:30 -0500"]
    assert all(p.original.timestamp() == p.local.timestamp() for p in repeated)
def test_no_invented_date(self):
    assert [p.day.state for p in edges] == ["outside", "usable", "usable", "outside"]  # 7、8、12、13
    assert all(p.local is None and p.day is None and p.reason for p in stopped)
```

- [x] **Step 2** 运行 `calendar_tests calendar_dates`，确认缺 `locate` 或偏移、日期断言红灯。
- [x] **Step 3** 在 `calendar_dates.py` 实现 `locate`。对缺失、无时区、无效表头和 `datetime.max` 带 UTC 偏移转东八区溢出分别测试 stopped。仅对可靠瞬间调用 `astimezone(ZoneInfo(...))`，比较两个 date，保留原时区名及偏移。缺行和超覆盖返回不同 day.state。
- [x] **Step 4** 运行 `calendar_tests calendar_dates calendar_coverage`，全部通过。
- [x] **Step 5** 独立提交。

```sh
calendar_commit "Resolve first due instants in the supplied calendar zone" calendar_dates.py tests/test_calendar_dates.py
```

### Task 4: 找到首个有据可查的工作日（C05、C08、F4）

**Files:** 修改 `calendar_dates.py`、`tests/test_calendar_dates.py`。

**Interfaces:**
- Consumes: `locate(coverage: Coverage, first_due: datetime | None) -> FirstDay`、`Coverage.at(day: date) -> Day`。
- Produces: `next_workday(coverage: Coverage, first: FirstDay) -> WorkdayHint | None`，提示含 `target: Day | None`、`rest: tuple[Day, ...]`、`blocked: Day | None` 和 `reason: str`。仅用于符合条件的维护项。

- [x] **Step 1** 在原测试模块新增用例。用 §1 示例和独立变体，障碍之后故意安排一天工作。

```python
def test_first_workday_only(self):
    assert one.target.day == jan(9) and one.target.positions == (2,)
    assert tuple(d.day for d in long.rest) == (jan(8), jan(9)) and long.target.day == jan(10)
    assert already_working is None and uncertain_first is None
def test_stop_at_first_obstacle(self):
    assert [h.blocked.state for h in hints] == ["missing", "conflict", "insufficient", "duplicate"]
    assert all(h.target is None and h.blocked.day == jan(9) and h.reason for h in hints)
def test_end_of_coverage(self):
    assert all(h.target is None and h.reason == "请补充后续覆盖" for h in (outside, maximum))
```

- [x] **Step 2** 运行 `calendar_tests calendar_dates`，确认因缺 `next_workday` 失败。
- [x] **Step 3** 在 `calendar_dates.py` 增加上述函数。从首期可用休息日开始记录路径，先比较末日再向次日推进。首个工作日或不确定日立即停止。末日后的越界工作行与仅有 `date.max` 休息日两例，均不得外推。
- [x] **Step 4** 运行 `calendar_tests calendar_dates calendar_coverage`，旧时区测试和新路径全部通过。
- [x] **Step 5** 独立提交。

```sh
calendar_commit "Stop maintenance calendar hints at the first uncertain day" calendar_dates.py tests/test_calendar_dates.py
```

### Task 5: 从最新稿提取日历依赖并匹配引用（C02、C09–C12）

**Files:** 新建 `calendar_items.py`、`tests/test_calendar_items.py`。参照 `activation_current.py`、`activation_items.py`。不改原服务。

**Interfaces:**
- Consumes: `read_plan_activation_gaps(asset_id: UUID) -> GapReport` 的 `current: Current`，以及 `prepare(candidate: Candidate) -> Prepared`。
- Produces: `select_items(current: Current, data: Prepared) -> tuple[TrialItem, ...]`。每项含 `gap: Gap`（原明细和职责）、`ref: str | None`、`first_due: datetime | None`、`blockers: tuple[str, ...]`、`maintenance_calendar: bool` 和 `notice: str`。

- [x] **Step 1** 使用 `tests/simulation_fixtures.py` 的 `SimulationFixture.ready()`，以当前报告为底稿，用 `replace` 分别改变依赖值做纯函数表测。用真实复核、更换模板和计数损坏验证选取范围，参照 `tests/test_activation_current.py`。

```python
def test_reference_identity(self):
    assert [bool(x.blockers) for x in refs] == [False, True, True, True, True]  # " C1 "、C01、c1、C2、空
    assert refs[0].notice == "按 C1 第 3 版试核，计划未指定版本"
    assert {"missing_ref", "missing_due"} <= set(empty.blockers)
def test_rules(self):
    assert flags == [True, True, True, False, False, False]  # 维护日历、双触发、厂家日历、厂家每班、每班、点检日历
    assert without_calendar == ()  # 纯状态、运行量、厂家底层未选、排除、待判断
def test_stale_or_partial(self):
    assert stale == () and current_after_replacement.reference
    assert "reconfirm" in changed.blockers and "invalid_header" in invalid.blockers
    assert [x.gap.item_id for x in partial] == [self.m]
    assert damaged_both == ()
```

- [x] **Step 2** 运行 `calendar_tests calendar_items`，确认缺 `select_items` 或错误选取断言失败。
- [x] **Step 3** 在 `calendar_items.py` 实现接口。仅取 current.gaps 中 kind 为 external、code 为 calendar 的明细，按 item_id 保持原顺序，不读 reference。用同明细 reconfirm 和 `dict(gap.values)` 中 calendar、first_due、rule、underlying 判定。trim 后区分大小写和前导零，缺引用、错引用、缺时点、重确认、坏表头各有原因。厂家文件版本不参与。分支矩阵按 `tests/test_activation_items.py` 用真实规则输出，未受损侧仍可核对。损坏共用复核用 `ApplicabilityItem._writer.filter(plan_item_id=self.m).update(note="")`，依据 `tests/test_activation_comparison.py` 再查一次。
- [x] **Step 4** 运行 `calendar_tests calendar_items activation_items activation_current`，全部通过，选取本身用 `assertNumQueries(0)`。
- [x] **Step 5** 独立提交。

```sh
calendar_commit "Match current calendar dependencies without restoring stale rows" calendar_items.py tests/test_calendar_items.py
```

### Task 6: 在同一份证据上组装 P-100 试核报告（C01、C03、C07–C13）

**Files:** 新建 `calendar_report.py`、`tests/test_calendar_report.py`，扩充 `tests/calendar_fixtures.py`。

**Interfaces:**
- Consumes: `summarize(data: Prepared) -> Coverage`、`select_items(current: Current, data: Prepared) -> tuple[TrialItem, ...]`、`locate(coverage: Coverage, first_due: datetime | None) -> FirstDay` 和 `next_workday(coverage: Coverage, first: FirstDay) -> WorkdayHint | None`。
- Produces: `build_calendar_report(data: Prepared, gaps: GapReport) -> CalendarReport`。返回 `coverage, current, formal, scope, lines`，中间三项取自 gaps。每个 `TrialLine(item, first, hint, message, advice)` 含 TrialItem 与可空的 FirstDay、WorkdayHint。测试夹具 `CalendarFixture(P100Fixture).calendar_p100(self) -> None`。

- [x] **Step 1** 调用 `checked_p100()` 后，使用 `TriggerChange(id, "save", values)` 传完整参数，保留依据和班次。`maintain` 对 self.m 用 `dict(TIME, basis="维护1", first_due=t1)`、number=2，`inspect_save` 对 self.o 用 `dict(SHIFT, basis="点检3", shift_basis="班末", first_due=t2)`、number=5。均传 review=5、expected_round=2。t1、t2 分别取 2027-01-08 08:00 +08:00 和 01-09 18:00 UTC。TIME 来自 `tests/test_trigger_rules.py`，SHIFT 和 P100Fixture 来自 `tests/simulation_fixtures.py`。先读 gaps，组装放在零查询断言内。

```python
def test_p100(self):
    assert (r.current, r.formal, r.scope) == (gaps.current, gaps.formal, gaps.scope)
    assert (r.current.header.config_number, r.current.header.inspection_number) == (3, 6)
    assert r.current.counts == (0, 4, 2) and r.coverage.counts == (5, 3, 1, 1, 0, 0)
    m, o = r.lines
    assert (m.item.gap.task_id, m.hint.target.day, m.hint.target.positions) == ("M01", jan(9), (2,))
    assert o.item.gap.task_id == "O01" and o.first.local.isoformat() == "2027-01-10T02:00:00+08:00"
    assert o.first.day_delta == 1 and "首期缺日" in o.message and o.hint is None
    assert [g.code for g in r.current.gaps] == ["calendar", "calendar", "schedule", "overnight"]
def test_local_fact_survives(self):
    assert "首期有记录" in maintenance.message and "首期超出覆盖期" in outside.message
    assert other_missing.current.counts[0] > 0 and other_missing.lines[0].first.day.state == "usable"
    assert all(x.first is None and x.advice for x in blocked)
    assert all(x.hint is None for x in inspections_and_shifts)
def test_partial_and_history(self):
    assert partial.current.coverage == "仅统计已核实部分" and len(partial.lines) == 1
    assert damaged_history.lines == before.lines and reselect.lines == ()
```

- [x] **Step 2** 运行 `calendar_tests calendar_report`，确认缺组装函数或误将清单整体异常当作全项目阻断。
- [x] **Step 3** 在 `calendar_report.py` 实现接口。每次汇总一次。缺项目仍返回日历，保留无稿、重选、无法核实等 current 原义。按任务 5 阻断原因给补正提示，正常项按设计 §5.2 命名，显示换日方向、关联行和停止原因。仅合格维护项计算 hint。分别以 `SimulationFixture.ready()` 配合改坏 `InspectionCounter`、仅改坏 `seed_round("checked")` 的 `PlanReviewRound.payload`、`replace_template()` 触发重选。只在测试库用 `_writer` 制造损坏。补测日历有记录但缺其他依据仍保留内部待办，两类计数不相加。
- [x] **Step 4** 运行 `calendar_tests calendar_report calendar_items activation_comparison`，全部通过，报告组装和遍历零查询。
- [x] **Step 5** 独立提交。

```sh
calendar_commit "Explain candidate calendar evidence alongside unchanged formal gaps" calendar_report.py tests/calendar_fixtures.py tests/test_calendar_report.py
```

### Task 7: 交付只读查询并验证并发边界（C01、C02、C11–C14、F5）

**Files:** 新建 `asset_plan_calendar.py`、`tests/test_asset_plan_calendar.py`、`tests/test_calendar_races.py`。

**Interfaces:**
- Consumes: `prepare(candidate: Candidate) -> Prepared`、`read_plan_activation_gaps(asset_id: UUID) -> GapReport`、`build_calendar_report(data: Prepared, gaps: GapReport) -> CalendarReport`、测试夹具 `CalendarFixture.calendar_p100()`。
- Produces: `preflight_plan_calendar(asset_id: UUID, *, candidate: Candidate) -> CalendarReport`。同模块导出 Candidate、DayRow、CalendarReport 和入口，无可写或可授权参数。

- [x] **Step 1** 以 `sample()` 和只把 9 日改为休息的第 2 版，按 2、3、2、同名但改了 9 日安排的第 3 版顺序查询。保留第 3 版结果后改原列表。复用 `tests/test_activation_service.py` 的 ReadOnly.counts、assert_frozen 和 SQL 检查方式，不调用写死旧入口的 check_read。

```python
def test_explicit_versions_and_no_alias(self):
    assert two == two_again and three.lines[0].hint.target.day == jan(9)
    assert two.lines[0].hint.blocked.day == changed_three.lines[0].hint.blocked.day == jan(10)
    assert three.current.counts == (0, 4, 2) and len(three.coverage.data.rows) == 5
def test_boundaries(self):
    assert unknown == "asset_not_found" and empty.current.state == "尚未建稿"
    assert empty.coverage.counts[2] == 1 and excluded.current.counts == (0, 0, 0)
    assert empty.lines == excluded.lines == ()
def test_read_only(self):
    assert calls.call_count == 1 and before_counts == self.counts()
    assert all(sql.startswith('SELECT ') and not locks.search(sql) for sql in business_sql)
    self.assert_frozen(result)
    assert before_gaps == after_gaps and before_lock == after_lock
    assert single_queries == many_queries
def test_errors_and_refresh(self):
    assert error_code == "activation_gaps_changed" and attempts == 2
    for name in ("snapshot", "verified", "draft_number", "gaps"):
        with self.assertRaises(TypeError):
            preflight_plan_calendar(pk, candidate=sample(), **{name: True})
def test_transaction_views(self):
    assert before != fresh and during == (before if self.mode == "standalone" else fresh)
    assert mode_before == mode_after and isolation_before == isolation_after  # 回滚恢复前对比
```

- [x] **Step 2** 运行 `calendar_tests asset_plan_calendar`，确认新入口缺失。按上文启动隔离库，运行 `calendar_pg test apps.maintenance.tests.test_calendar_races -v 2`，确认并发测试指向同一缺失入口。
- [x] **Step 3** 在 `asset_plan_calendar.py` 实现签名，先固定输入，再调用原入口一次，最后纯组装。禁止后续补查或自行重试。沿用 `tests/test_activation_consistency.py` 的持续变动例验证原错误 `activation_gaps_changed` 原样传出。拒绝传入 snapshot、verified、draft_number 或替代报告。
- [x] **Step 4** 用独立夹具覆盖未送审、待审、退回和模拟核对完成，前后对比缺口、模拟决定及待审编辑保护。按 ReadOnly 的正则排除四种 FOR 锁，业务 SQL 转大写后只许 SELECT，读取结果零 SQL。固定同一模板和证据结构，分别增加清单行、试核项，比较每次入口调用 SQL 数。用 `wraps` 观察公开缺口查询次数，保留真实数据库访问。
- [x] **Step 5** 在 `tests/test_calendar_races.py` 用 `tests/test_simulation_read_races.py` 的 `interleave(read, write, needle)`。改稿和点检修订照 `tests/test_activation_races.py` 的 test_draft 和 test_edit，暂停点分别是 `maintenance_assetplanversion`、`maintenance_inspectioncounter`。换版用 `self.ready()` 后在 `maintenance_templatereview` 暂停，执行 `self.replace_template()` 替换当前仍在用的模板，重查须见“须重选”。每种写入分别在独立读取、外层 atomic、手动事务中验证上方断言，比较完整报告。手动事务在 finally 回滚并恢复。只在非 PostgreSQL 跳过真实并发。
- [x] **Step 6** 运行以下命令，SQLite 只跳过 PostgreSQL 专项，隔离库须实际通过全部新增用例，含三类写入 × 三种事务。按上文单独停机。

```sh
calendar_tests calendar_input calendar_coverage calendar_dates calendar_items calendar_report asset_plan_calendar calendar_races &&
calendar_pg test apps.maintenance.tests.test_{calendar_input,calendar_coverage,calendar_dates,calendar_items,calendar_report,asset_plan_calendar,calendar_races} -v 2
```

- [x] **Step 7** 独立提交。

```sh
calendar_commit "Expose a read-only calendar preflight at one consistent plan revision" asset_plan_calendar.py tests/test_asset_plan_calendar.py tests/test_calendar_races.py
```

## 七项完成后的分支审查与验收

1. 确认 `git status -sb` 干净，记录 `git log --oneline 78f999f..HEAD` 和 `git diff --stat 78f999f HEAD`。请未参与实现的独立审查者读完整分支、设计、计划及相关既有服务，逐项核对 C01–C14 和 F1–F5，列位置、复现输入、业务影响及严重度。
2. 逐项复核发现，确认的缺陷各自先写失败回归、再最小修复、独立提交。复核修复范围。未解决问题显式列出，不能将未完成的验证记为通过。
3. 在修复后的同一提交新建私有 PostgreSQL 16，依次执行上文启动、核验、最终全量及停机。两库均须覆盖现有模拟送审、编辑、缺口、历史、预检和工单。记录检查结果、用例总数、通过数、跳过名与原因、失败数及停机证据。
4. 在本计划、`STATUS.md` 及 [Task 12 待办](2026-11-30-equipment-maintenance-backlog.md) 记录提交、验收和风险，复跑 `./scripts/codex-check` 与 `git diff --check`，按路径另交文档。保留本地分支，等待用户决定集成方式。

## 实施与验收记录

2026-12-21 用户批准 `c0fca08` 计划并选择当前会话逐项 TDD。实现位于本地 `codex/task12-phase-seventeen`。本节记录实际执行情况，前文保留任务说明。

| 任务 | 独立提交 | 红灯与回归证据 |
| --- | --- | --- |
| 1 | `926889c` | 保留原行、位置和版本。类型混淆、调休缺依据、坏行逐一定位。6 项通过 |
| 2 | `30997e5` | 同日第三行冲突、闰日缺口、倒置范围、越界和无效日期。输入及覆盖 12 项通过 |
| 3 | `1e6d9df` | 双向跨日、午夜、回拨与无效日期换算。时区及覆盖 9 项通过 |
| 4 | `82cc370` | 遇重复、冲突、缺日或资料不足停止。末日及日期上界不溢出。12 项通过 |
| 5 | `ce58d5a` | 引用匹配、各规则分支、待重确认、重选及单侧损坏。21 项通过 |
| 6 | `709f84c` | P-100 五日样例、跨日、各状态和历史隔离。组装不发查询。18 项通过 |
| 7 | `bca3967` | 单次读取、版本复查、四种模拟状态和三种写入 × 三种事务。新增 43 项，SQLite 34 通过、9 跳过，PostgreSQL 全部通过 |

[内部入口](../../../apps/maintenance/asset_plan_calendar.py)为 `preflight_plan_calendar(asset_id, *, candidate)`。合成样例见[夹具](../../../apps/maintenance/tests/calendar_fixtures.py)和[报告断言](../../../apps/maintenance/tests/test_calendar_report.py)。M01 首期 1 月 8 日休息，参考工作日为 9 日。O01 跨到 10 日，清单缺行。11 日有冲突。应有 5 天，可用 3 天、缺失 1 天、冲突 1 天。原查询仍为内部待办 0、外部待核 4、涉及 2 项。

### 整分支独立审查与整改

独立审查覆盖 `78f999f..bca3967` 的 11 个提交、18 个文件及相关既有服务。无严重问题，有两项重要问题、两项次要问题。实现者复现后，将受阻时互相矛盾的两条提示按影响工程师判断的问题处理。以下三项均先看见回归失败，再分别修复、专项复跑并提交。

| 提交 | 问题和处理 | 专项 |
| --- | --- | --- |
| `a329232` | 主机可加载的 `posixrules` 和未指定地点的 `Factory` 不能据以核对首期。仅接受系统列出的有效时区名，排除占位及系统键，仍保留日历自身诊断 | 21 通过 |
| `46ddc70` | 来源及目标同为纽约时区时，回拨的两个 01:30 曾被判断相等。首期证据增加含原偏移的 ISO 值，比较和集合去重均能区分 | 15 通过 |
| `8b3d2ed` | 缺首期或待重确认时，项目只说明候选版本和停止原因，不再同时声称已试核 | 18 通过 |

**保留的一项测试改进。** C12 的自动化场景把共用复核损坏放在模板已换版之后。为排除换版的影响，另用内存 SQLite 在模板未换版时只损坏共用复核，确认两项试核变为空、诊断为 `review_inconsistent`、总量未知且日历诊断不变。这个单独场景未加入本期自动化套件。已有[第十六阶段测试](../../../apps/maintenance/tests/test_activation_current.py)覆盖底层核验。审查后的修复由实现者复核和验收，未另作第二轮独立审查。

### 双库全量验收

仅在独立工作树用合成数据运行。两轮均使用内存 SQLite 和新建的私有 PostgreSQL 16.15，核验清单逐一比对完整测试名。

| 提交 | 后端 | 发现 | 通过 | 跳过 | 失败 | 耗时 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `bca3967` | SQLite | 1,196 | 1,047 | 149 | 0 | 71.813 秒 |
| `bca3967` | PostgreSQL | 1,196 | 1,195 | 1 | 0 | 141.427 秒 |
| `8b3d2ed` | SQLite | 1,200 | 1,051 | 149 | 0 | 77.313 秒 |
| `8b3d2ed` | PostgreSQL | 1,200 | 1,199 | 1 | 0 | 147.463 秒 |

- 最终新增 47 项含审查后补入的 4 项。SQLite 通过 38 项，另 9 项真实并发在 PostgreSQL 上均执行。PostgreSQL 通过全部 47 项。两库测试名一致，无共同跳过。
- SQLite 仅跳过 PostgreSQL 专项，含原有并发覆盖 3、并发 14、并发提交 61、约束标识 1、行锁 56、快照设置 1、事务覆盖 4 和新增并发 9。PostgreSQL 仅跳过 `test_apply_rejects_sqlite_without_bypassing_vendor_guard`。
- 两库 `manage.py check` 零问题，`makemigrations --check --dry-run` 无变化。所有自建 PostgreSQL 实例均已正常停止，PID 文件和套接字已消失。项目检查和全分支空白检查通过。

未触碰业务数据库，未新增表或迁移。候选清单的真实性、实际工厂时区、班次和跨夜归属仍须另行核实。查询不授予审批、生效或派工资格。尚未推送或合并。
