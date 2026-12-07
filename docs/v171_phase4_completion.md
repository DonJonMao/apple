# HealthZIP v1.7.1 Phase 4 交付记录

## 起点与入口

从 `DonJonMao/apple` 的 `feat/healthzip-product-redesign` 分支 `2a38c8f38398ef8faed37ad18050d6ce9a2775be` 增量开发。起点为已推送的 Phase 3 审计修复。沿用 Phase 0 最近一次权利审计与 Phase 1–3 交付口径。本记录、Phase 4 代码、回归测试和合成浏览器证据随同一提交交付。

- **复盘 → 训练日**可按当地日期生成日复盘。同日场次分别显示实际组、显式计划、可比历史、训练前绑定和当时的可见状态。日视图区分无场次、只有热身、当时无有效回顾及回顾无数值候选。
- **复盘 → 周月复盘**分别从底层事实生成报告。点击一条发现可查看冻结轨迹与原组或身体样本。返回保留报告版本、筛选和页码。可从同一报告打开已保存的日期切片或在目录中打开之前发行的版本。
- **报告阅读**提供概览、肌群与动作、身体、证据、完整轨迹和审计。历史目录支持日期、周期、冻结正文搜索和稳定分页。轨迹目录在完整已保存集合中应用日期、动作名、正式肌群、结局、表现和证据组合条件，再排序分页。

## 实现与历史兼容

`training/session_review.py`、`training/review_binding.py` 和工作台桥接共享 `binding_as_of`。关闭解释保留来源事件、实际时间、入账时间、签发可见性、候选拒绝原因及原关闭回执。已记录的实际工作边界优先。无工作组时使用结束或中止源事件中的实际结束。实际时点不足或矛盾时标为不可验证。补录首组从该时点前已可见的版本按已保存签发顺序选取最近合格的结果，再核对计划、目标、限制及可回放的权限和源修订。旧回执以只读方式重新解释。签发对象仍可按原身份回查。

`workflows/calendar_facts.py`、`period_report.py` 和 `multi_period.py` 共享当地日历左闭右开窗口与可见性 cutoff。日报需要独立日期和冻结身份，故扩展既有 `joint_period_report`，复用内容寻址报告对象与分析 run。周月报告保存同合同的逐日引用。整期与对照期直接按源事实重算。Phase 2 的正式映射、父组去重、直接与间接角色、动作条件和纵向观察保持可追溯。未审核映射不会产生定量组数。需要重测或局部测量的判断保留各自证据门槛。

`report_objects.py`、`report_catalog.py`、`report_reading.py` 保存轻量目录与所选轨迹的原始详情引用。按轨迹与记录成员关系验证深链接。冻结 Markdown、原对象及旧日切片通过现有读取或者旧格式回退读取。旧版缺少的目标、映射、绑定或原始引用明确提示。审计下载继续经过当前阅读权限检查。

既有原始身体记录与主观记录沿用原报告字段形状。新版将身体来源修订独立冻结，在查看原始观测时按记录引用读取。

`ui/review_page.py`、`ui/phase4_report.py` 和 `ui/report_jobs.py` 接入真实 `app.py` 的复盘入口。生成时一次捕获 cutoff，在临时连接计算。异步请求按工作区与范围合并，已发布请求按稳定身份回查。分析记录、内容对象和报告行在既有 SQLite 中一起提交。报告浏览及打开历史不会创建新 run。显式重析用新请求与新截止。

相邻改动涉及 `analytics/body_metrics.py`、`analytics/training_performance.py`、`analytics/training_progress.py`、`analytics/v13.py`、`workflows/longitudinal.py`、`ui/training_bridge.py` 和 `ui/strength_component/workbench.js`。这些文件分别提供冻结来源与观测时点、轨迹条件、目标索引及工作台绑定读取。`tests/training/test_v171_session_review.py` 随回执语义更新既有回归断言。新增专项与浏览器入口见下表和复现命令。

## 验收矩阵

| 用例 | 预期与核查 |
| --- | --- |
| P4-A1 | 基准在 10:00 补录 09:20 实际结束时错误绑定 09:35 回顾。完成和中止两条服务路径都复现。修订后晚发时关闭为空，09:10 合格正例仍绑定。核对原对象、热身、工作台桥接、旧回执兼容和两个时间。 |
| P4-A2 | 基准因最新 V2 晚发而遗漏 V1。修订后工作台、跨连接和日报均可选出 V1。专项还覆盖两版都晚发、等时按签发顺序、边界前后计划及身体事实变化、规则撤销、旧空或非空回执、跨用户与跨场以及并发与幂等。 |
| P4-B1 | `test_v171_phase4_calendar_facts.py` 核对 6 月 1 日 2 场 4 组，6 月 1–7 日 3 场 5 组，6 月整月 5 场 8 组，6 月 29 日至 7 月 5 日 2 场 5 组。S0 仅归五月，S6 在七月起点，核对每个原组和去重场次。更改多期预览长度后六月结果一致。无正式映射及无睡眠时实际计数仍可读。 |
| P4-B2 | 同一训练日补录实际场次、纠正旧组、增加身体修订及撤销映射和规则。显式重析得到新 run 和报告身份。旧 Markdown、旧日对象和完整历史审计包逐字节保持。相邻 Phase 2 测试保留单动作、证据不足、各动作分化和局部形态欠测的门禁。 |
| P4-C1 | `test_v171_phase4_catalog.py` 核对 35 份并列报告与最旧一页、正文搜索越过首 30 条、13 条轨迹组合筛选、同日 4 个观测及 101 条原明细的 50／50／1 分页。跨用户、跨报告对象和原组必须通过归属校验。 |
| P4-C2 | `phase4_report_browser.py` 通过真实应用打开桌面和窄屏复盘，核对周／月发现的原组 UUID 与 `60 kg × 8 次 · RIR 2`。返回保持报告、查询和第 2 页。日报打开同日两场，A1 为空，A2 为 V1，直接历史链接和重载一致。默认正文检查 UUID 和哈希缺席。 |
| P4-C3 | `test_v171_phase4_report_jobs.py` 检查生成期间离开并返回、同范围请求合并、后台任务缓存淘汰后按持久化身份恢复和跨工作区隔离。以 SQLite 失败注入验证无部分报告发布，失败后可以重试，期间训练能保存。 |
| Phase 3 | 重跑 P3-01 和 P3-05 的普通工作台路径。专项验证热身限制和草稿冲突阻止旧候选，但可保存实际，改成热身后最新修订号也无法确认旧数值，补录不得绑定晚发回顾。慢和普通节奏分别保存 `7 次 / 400 分钟`、`11 次 / 480 分钟`，缺配对保留缺失。 |

## 复现与保护

以隔离源码快照、临时 SQLite 和合成知识库运行。专项入口如下。

```sh
python -m pytest -q --tb=short \
  tests/training/test_v171_phase4_review_binding.py \
  tests/training/test_v171_phase4_calendar_facts.py \
  tests/integration/test_v171_phase4_catalog.py \
  tests/integration/test_v171_phase4_report_jobs.py \
  tests/integration/test_product_repair_backend_benchmark.py
ruff check --no-cache src app.py tests
node --check src/healthzip/ui/strength_component/workbench.js
git diff --check
```

四组 Phase 4 专项与既有报告后端基准共 35 项通过。Ruff、工作台 JavaScript 语法及 Git 差异检查通过。

全量 pytest 先用 `python -m pytest --collect-only -q` 收集 234 个文件中的 3,086 个用例，再用 `python -m pytest -q --tb=short` 分 12 片在各自的隔离目录运行。3,085 项通过。唯一失败是 `tests/integration/test_import_and_analysis.py::test_stream_import_persists_supported_data_and_is_idempotent`，第 27 行因 `sleep.nights` 为空触发断言。相同环境在基准 `2a38c8f` 上运行该测试文件得到 2 项通过及同一失败。本轮无新增 pytest 失败。

准备 Playwright 和 Chromium 后运行浏览器验收。执行环境为本地回环地址设置了 `NO_PROXY` 和 `no_proxy`，为浏览器配置了 `PLAYWRIGHT_BROWSERS_PATH` 和系统库路径。

```sh
PYTHONPATH=src python tests/training/phase4_report_browser.py --output "$(mktemp -d)"
PYTHONPATH=src python tests/training/phase3_session_review_browser.py --output "$(mktemp -d)"
```

Chromium `158.0.8127.18` 的两组回执与截图取自合成库。

- 1440 px：[周报原组](../artifacts/v171_phase4/browser/week-1440-original.png)、[月报原组](../artifacts/v171_phase4/browser/month-1440-original.png)、[日报场次](../artifacts/v171_phase4/browser/day-1440.png)
- 390 px：[周报原组](../artifacts/v171_phase4/browser/week-390-original.png)、[月报原组](../artifacts/v171_phase4/browser/month-390-original.png)、[日报场次](../artifacts/v171_phase4/browser/day-390.png)
- [Phase 4 断言回执](../artifacts/v171_phase4/browser/phase4-results.json)记录报告及原组身份、返回后的查询和页码，以及日报重载结果。
- [Phase 3 断言回执](../artifacts/v171_phase4/browser/phase3-results.json)记录 P3-01、P3-05 和 320 至 1440 px 工作台检查。[窄屏工作台截图](../artifacts/v171_phase4/browser/phase3-bench-mobile.png)

实际变更集中在训练时序绑定、现有周期报告工作流与存储、冻结目录、复盘页及工作台桥接。正式映射和规则只在合成测试库中设置，未增加数据库。比较了 29 个现有数据库及旁车、25 个资料 PDF 和 21 个原有未跟踪文件的大小与纳秒修改时间，结果一致。生产数据、知识库、Gold、holdout、历史对象和发布状态无本轮写入。浏览器结果来自 Chromium 桌面与窄屏视口。

## Phase 4 审计修复

审计起点为 `ef0184350b0cd417bd8691e2e3c910e8398e7b35`。开始时本地分支与 GitHub 的 `feat/healthzip-product-redesign` 均指向该提交。基准与修订分别使用独立源码检出、临时 SQLite 和合成知识库。新生成的报告使用 `joint-period-report-4.7.0`，原报告按原 ID、截止和冻结对象回读。

| 审计用例 | 基准观察 | 修订及核对 |
| --- | --- | --- |
| R1.1–R1.4 有氧与 Workout 原记录 | 纯跑步日的页面和 Markdown 显示无训练。周报已保存四条轨迹值，但原记录显示「读数未记录」。 | `calendar_facts.py`、`period_report.py` 和 `phase4_report.py` 共享运动标签及日空态口径。页面和下载均显示 1 次跑步、5 公里、30 分钟和 0 场力量。`report_catalog.py` 按冻结 Workout 身份配对，周报原记录显示 `5,000.00 m`、`1,800.0 s`、`6:00/km（360 s/km）`、`2.78 m/s`，月报可下钻查看来源和修订。专项覆盖混合日、空日、缺距离及距离订正前后的报告。 |
| R2.1–R2.4 历史可比性 | 原回顾状态为 `history_not_comparable`，合格原组集合为空。日报把 `30 kg × 5 次` 列在「训练前计划与可比历史」，没有说明器械差异。 | `calendar_facts.py` 保留训练域的逐组判定、原因和可比组集合。`report_reading.py` 与 `phase4_report.py` 在「核对历史组」显示「同动作历史，器械不同」，保留日期、重量、次数和原组。专项覆盖同器械正例、同场混合、首次组、有绑定和无绑定两条路径，以及旧快照无法证明时的「可比性判定未保存」。 |
| R3.1–R3.4 实际结束时间 | 截止日对象的场次结束为 17:05，页面与正文把首组完成 17:01 当作整场结束。 | `report_reading.py` 统一页面与 Markdown 的标签。合成场次显示「首组开始 17:00」「首组完成 17:01」「整场实际结束 17:05」和「首组入账 17:30」。专项核对源事件与原组，覆盖进行中冻结后再结束、同日多场、无工作组的完成和中止，以及 A1 在 09:20 实际结束、09:35 晚发、10:00 补录时无绑定。 |
| R4.1–R4.5 当时签发的候选 | 冻结场次有受许可的 V1 和候选数 3。日报没有可打开的候选入口。 | `report_catalog.py` 由报告、日期、场次的冻结成员关系锁定 V1，`phase4_report.py` 的「查看当时的回顾」逐次复核当前许可。可见候选为 `60 kg × 8 次` 两条及 `55 kg × 8 次` 一条，按动作、组号和选项号区分，另有已保存理由。A2 验证 09:00 的 V1 先于 09:20 实际开练，09:30 的 V2 不能由该场日报打开。专项覆盖无绑定、无数值、撤权、错场和错用户，复读前后的签发、分析、计划及实际组修订一致。普通 Markdown 和审计包保留冻结内容。 |
| R5.1–R5.4 训练日完整轨迹 | 有 23 个工作组的独立日报显示 0 条冻结轨迹。 | `report_objects.py`、`report_catalog.py` 与 `phase4_report.py` 从同一份冻结日对象提供完整目录。搜索卧推、打开场次、核对全部 23 个唯一工作组，热身归另一场。返回保持报告及查询，冻结原组链接可再次进入。专项覆盖同日跨场、同场不同节奏、按组号稳定分页 `50 / 50 / 1`、跨报告与跨用户拒绝、订正前后的原修订，以及只保存摘要的旧日提示。 |

### 回归命令

```sh
python -m pytest -q --tb=short \
  tests/training/test_v171_phase4_day_facts_audit.py \
  tests/training/test_v171_phase4_report_review_reading.py \
  tests/training/test_v171_phase4_calendar_facts.py \
  tests/training/test_v171_phase4_review_binding.py \
  tests/integration/test_v171_phase4_catalog.py \
  tests/integration/test_v171_activity_progress.py \
  tests/integration/test_v171_phase4_report_jobs.py \
  tests/integration/test_v171_phase3_action_review.py \
  tests/integration/test_v171_phase3_workbench_review.py \
  tests/integration/test_product_repair_backend_benchmark.py
ruff check --no-cache src app.py tests
node --check src/healthzip/ui/strength_component/workbench.js
git diff --check
```

基准和修订用相同应用 Python、fixture 与 `python -m pytest -q --tb=short tests/integration/test_import_and_analysis.py` 单独运行，均为 2 通过、1 失败。失败仍是第 27 行 `test_stream_import_persists_supported_data_and_is_idempotent`，实际 `sleep.nights == []`。原断言保留。

相邻训练和报告回归继续核对 A1/A2、异步任务、用户与目录权限，以及 6 月 1 日 2 场 4 组、首周 3 场 5 组、六月 5 场 8 组的手算值。

### 浏览器与历史兼容

基准和修订均用 Chromium `158.0.8127.18` 从 `app.py` 进入复盘，五项主路径在 1440 px 桌面与 390 px 窄屏通过。R1 和 R3 使用浏览器下载的 Markdown 做断言，并与 SQLite 内的冻结字节核对。R2 展开真实动作历史，R4 打开候选详情并在撤权后验证同一浏览器重载和新连接，R5 搜索、读取原组、返回筛选并重开冻结链接。

```sh
# 从修订版检出目录运行。baseline_root 指向 ef01843 的独立检出。
PYTHONPATH="$baseline_root/src:." python tests/training/phase4_audit_browser.py \
  --baseline --app-root "$baseline_root" --output "$evidence_dir/baseline"
PYTHONPATH=src:. python tests/training/phase4_audit_browser.py --output "$evidence_dir/revised"
PYTHONPATH=src python tests/training/phase4_report_browser.py --output "$evidence_dir/phase4-adjacent"
PYTHONPATH=src python tests/training/phase3_session_review_browser.py --output "$evidence_dir/phase3-adjacent"
```

相同合成输入在两个版本中独立签发。回执记录报告、绑定、来源和原组身份。[基准 Chromium](../artifacts/v171_phase4/audit/browser-baseline.json) · [修订 Chromium](../artifacts/v171_phase4/audit/browser-revised.json) · [Phase 3 邻接 Chromium](../artifacts/v171_phase4/audit/browser-phase3-adjacent.json) · [Phase 4 邻接 Chromium](../artifacts/v171_phase4/audit/browser-phase4-adjacent.json)

旧版兼容另用基准真实生成两份日报、一份周报和一份月报，再用修订程序打开同一份合成库。核对原 Markdown、manifest 引用、完整冻结审计包哈希及原 run，周月沿原提供方标识仍能回查同一 Workout。旧日报从冻结日对象还原 23 个工作组，旧日与旧月的个人历史可比性及整场时间在读视图中恢复。打开不增加 run。显式重析另得新报告、新 run 和更正后的 Markdown。[旧报告生成回执](../artifacts/v171_phase4/audit/legacy-baseline.json) · [旧报告验收](../artifacts/v171_phase4/audit/legacy-reopened.json) · [旧报告 Chromium 下载](../artifacts/v171_phase4/audit/legacy-browser.json) · [旧版历史与时序](../artifacts/v171_phase4/audit/legacy-history-timing.json) · [同日协议分组](../artifacts/v171_phase4/audit/daily-protocols.json)

```sh
# 两个检出均使用同一应用 Python。validation_dir 是新建的临时目录。
(cd "$baseline_root" && PYTHONPATH="src:tests/training:$revised_root/tests/training" \
  python -m phase4_legacy_report_check seed --workspace "$validation_dir")
(cd "$revised_root" && PYTHONPATH=src:tests/training \
  python -m phase4_legacy_report_check check --workspace "$validation_dir")
(cd "$revised_root" && PYTHONPATH=src:tests/training \
  python -m phase4_legacy_report_check browser --workspace "$validation_dir")
```

### 结果与工作区

上述专项及相邻回归 78 项通过。全量使用 `python -m pytest --collect-only -q` 收集 236 个文件，再按文件分 12 片，在各自的隔离源码快照运行 `python -m pytest -q --tb=short --basetemp <分片临时目录> <分片测试文件>`。共收集 3,106 项，3,105 项通过，1 项为已知睡眠导入失败，较审计基准增加 20 项回归。Ruff、JavaScript 语法与 Git 差异检查通过。[全量分片回执](../artifacts/v171_phase4/audit/pytest-results.json)

要求的桌面与窄屏 Chromium、旧报告、下载正文及专项和全量回归均已执行。浏览器使用 Chromium 视口，实体手机与 Safari 未执行。剩余问题为上文的历史睡眠导入断言。原检出的数据库及旁车、资料文件、归档和未跟踪文件共核对 859 项，大小和纳秒修改时间一致。测试写入位于临时合成工作区，交付证据只包含合成记录和测试结果。

## Phase 4 修复复审

复审以 `2b411d2bee7a350461edc8bd56b4cf51b1950180` 为基准。新签发的报告使用 `joint-period-report-4.8.0`。R2、R3、R4 及原 R5 的 23 个工作组以原验收脚本回归。本轮补齐独立日报与冻结目录的四项覆盖。

| 项目 | 基准结果 | 修订结果 |
| --- | --- | --- |
| R1 跨午夜跑步 | 上海 11 月 3 日 23:50 至 4 日 00:20 的跑步在两份日报均为零，周报可读。 | 日和周月的逐日清单都按 Workout 当地开始日归属，实际结束和修订可见性分别受报告截止约束。11 月 7 日 20:00 签发时，3 日页面及正文显示 1 次、5 公里、30 分钟，4 日为空。3 日下钻和周报使用同一原记录。尚未结束和结束后尚未导入的两组对照均为空。 |
| R1 骑行和步行 | 两份日报均显示无训练。 | 骑行和步行分别显示 1 次、12 公里与 3 公里、各 30 分钟。日报从已完成且截止时可见的 Workout 读取原身份、来源、时长和距离。配速与速度按原适用范围留空。真正空日保留空态。 |
| R5 训练结局筛选 | 动作概览显示最大力量，目录仅提供未指定。 | 日目录给原组索引已冻结的有效动作目标及来源、范围和版本。「最大力量」只返回对应原组。「未指定」只匹配无有效指定的对照组。修改当前目标后重开仍使用报告内的目标。 |
| R5 身体原记录 | 58 bpm 日静息心率已冻结，日报完整轨迹显示空态。 | 身体原始读数进入日目录，可按指标搜索并打开。原记录卡显示读数、日期、来源、身份与修订。当前读数订正后，旧日报仍可核对冻结的 58 bpm。 |

`analytics/workouts.py` 的日历清单使用有界 Workout 修订查询。日与周月日切片按相同规则归属，周月的表现序列继续按跑步、游泳和椭圆机的原有适用范围计算。日目录使用版本 3，过去签发的目录按已有冻结日对象只读补充目标和身体原记录。旧日报没有冻结的 Workout 不补入，需显式重新生成。

### 复现与证据

准备应用虚拟环境、Playwright 和 Chromium。浏览器本地回环地址在 `NO_PROXY` 与 `no_proxy` 中。`baseline_root` 指向 `2b411d2` 的独立检出，`revised_root` 指向修订检出，`validation_dir` 指向新建的合成工作区。

```sh
PYTHONPATH="$baseline_root/src:." python tests/training/phase4_reaudit_browser.py \
  --baseline --app-root "$baseline_root" --output "$evidence_dir/baseline"
PYTHONPATH=src:. python tests/training/phase4_reaudit_browser.py --output "$evidence_dir/revised"
PYTHONPATH=src:. python tests/training/phase4_audit_browser.py --output "$evidence_dir/original-five"
PYTHONPATH=src:. python tests/training/phase4_report_browser.py --output "$evidence_dir/phase4-adjacent"
(cd "$baseline_root" && PYTHONPATH="src:.:tests/training:$revised_root/tests/training" \
  python -m phase4_reaudit_legacy_check seed --workspace "$validation_dir")
(cd "$revised_root" && PYTHONPATH=src:.:tests/training \
  python -m phase4_reaudit_legacy_check check --workspace "$validation_dir" && \
  PYTHONPATH=src:.:tests/training python -m phase4_reaudit_legacy_check browser --workspace "$validation_dir")
```

两种 Chromium 视口均复现基准问题并验证修订。浏览器先等待当前原记录卡出现对应的指标和值，再核对 Workout 身份、来源和日期。原五条主路径及周月下钻、返回和页码保留复跑通过。[复审基准](../artifacts/v171_phase4/reaudit/browser-baseline.json) · [复审修订](../artifacts/v171_phase4/reaudit/browser-revised.json) · [原五条主路径](../artifacts/v171_phase4/reaudit/browser-original-five.json) · [周月邻接验收](../artifacts/v171_phase4/reaudit/browser-phase4-adjacent.json)

独立复用 `2b411d2` 的已签发日报和周报。将当前模板目标改为肌肥大，并为同一身体来源补录 62 bpm 修订后，旧目标筛选仍指向最大力量原组，旧身体轨迹仍读到 58 bpm 原修订。旧报告 ID、运行 ID、目录和日对象引用、审计包哈希及浏览器下载字节一致。只读检查新增报告对象和运行数均为零。显式重析签发新报告和 run，读到跨午夜跑步与已可见的 62 bpm 修订。[旧报告基准](../artifacts/v171_phase4/reaudit/legacy-seed.json) · [冻结回读](../artifacts/v171_phase4/reaudit/legacy-reopened.json) · [浏览器回读与下载](../artifacts/v171_phase4/reaudit/legacy-browser.json)

```sh
python -m pytest -q --tb=short \
  tests/training/test_v171_phase4_day_facts_audit.py \
  tests/training/test_v171_phase4_report_review_reading.py \
  tests/training/test_v171_phase4_calendar_facts.py \
  tests/training/test_v171_phase4_review_binding.py \
  tests/integration/test_v171_phase4_catalog.py \
  tests/integration/test_v171_activity_progress.py \
  tests/integration/test_v171_phase4_report_jobs.py \
  tests/integration/test_v171_phase3_action_review.py \
  tests/integration/test_v171_phase3_workbench_review.py \
  tests/integration/test_product_repair_backend_benchmark.py \
  tests/integration/test_multi_period_boundaries.py \
  tests/integration/test_workout_heart_report.py
ruff check --no-cache src app.py tests
node --check src/healthzip/ui/strength_component/workbench.js
git diff --check
```

修订版专项与相邻回归 95 项通过。全量在 12 份隔离源码快照按文件分片运行 `python -m pytest -q --tb=short --basetemp <临时目录> <分片测试文件>`，共 3,111 项，3,110 项通过。唯一失败仍为 `test_stream_import_persists_supported_data_and_is_idempotent` 第 27 行。基准与修订分别以同一应用环境单独重跑，均为 2 通过、1 失败，`sleep.nights` 为空。Ruff、工作台 JavaScript 语法和 Git 差异检查通过。原工作区共 859 个数据库及旁车、资料文件、归档和未跟踪文件的大小与纳秒修改时间核对一致。[全量分片回执](../artifacts/v171_phase4/reaudit/pytest-results.json)

## 第二次复审收口

Phase 4 已签收。独立修复提交 `c176e34c65c4fefd6aaa0af099e23aa9fcb2932c` 保存疑似重复 Workout 的可见原记录，将待核对条目从确认次数和表现指标中排除，并保留睡眠阶段及站立分类在原记录卡的文字。基准实际签发的日报仍按原身份及字节下载，显式重析取得完整明细。Chromium 在 1440 px 和 390 px 各连续完成两轮原五条、上一轮四项及两条新路径。历史真实导入用例的睡眠夜数失败在基准和候选上相同。[Phase 5 收口验证](v171_phase5_validation.md#phase-4-收口) · [两轮 Chromium 证据](../artifacts/v171_phase5/browser-matrix.json)
