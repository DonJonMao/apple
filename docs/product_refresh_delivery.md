# 2026-11-30：训练整场复制与多期周月复盘

## 2026-12-01：R1–R6 修复续项

本轮从 `f45c96d325a7449136261a54ee5f9dc1b4dec475` 修复问题 1／4／7 的既有行为。完整验收统一登记于 [R1–R6 验收](repair_20261201_acceptance.md)，包括真实导入与原 Goal 六场、完整性和签发时间、来源方向、原 21 题同条件回放、普通报告各类第 17 条轨迹、历史原值和实际下载。下列 11 月 30 日交付及其 2/14 回放是保留的历史结果，不代表本轮修后分数。

## 2026-11-30 续项：身体—力量、知识适用性和统一阅读（问题 1、4、7）

本续项从实际 `4d2f5eae17b1eb5d9a5bab62ead699852907bf5f` 开始，分支仍为 `feat/healthzip-product-redesign`。实际主分支 `origin/main` 和 merge-base 均为 `351822c01f90d849a12c9140c178d18791cfd9bf`。开始时无已跟踪修改，五份未跟踪用户 PDF 保留；私人数据库和旧服务不用于验收，不部署、重启、推送或合并。机器可读身份及与主分支的代码差异见 [initial-state.json](../artifacts/sleep_strength_20261130/initial-state.json) 和 [差异清单](../artifacts/sleep_strength_20261130/merge-base-code-diff.txt)。下文原交付及失败记录保留。

2026-11-30 后续交付：用户追加授权提交并推送至现有功能分支。发布前再次核对607份受验输入与5份用户PDF的哈希不变，远端分支仍位于上述起始HEAD。仅纳入本轮源码、文档和可公开的合成验收工件；所有数据库、运行目录、用户PDF和忽略的日志留在本地。本文及冻结回执中的“未推送”描述属于原验收时点，后续GitHub交付不改写那些历史回执；本次仍不部署、重启生产服务或合并分支。

Phase 0 已完成实际入口审计及修改前冻结：`HEAD` 的源码、测试、工具另存隔离副本，以独立合成库执行原入口。指定四个集成测试文件共 **69 passed**，详见 [修改前结果](../artifacts/sleep_strength_20261130/baseline-regression.txt) 和 [JUnit](../artifacts/sleep_strength_20261130/baseline-regression.xml)。阶段顺序为 0 审计和基线、1 可复算描述、2 知识适用性、3 产品与冻结、4 回归和交付；各阶段的软件结果与独立专业审核分开登记。

| 原始数据 → 算法／规则 → 知识 → 冻结 → 页面 | 可重用实现及测试 | 确认缺失行为 | 本轮修改位置 |
| --- | --- | --- | --- |
| 训练事件／健康修订 → 原场次及条件身份 → 测量用途 → 原对象 → 力量历史 | `TrainingService`、`ordinary_review`、`source_revision`；时态／训练事件测试 | 正常组件只显示最近一场，遗漏已返回的上上次及身体快照 | `training/current.py`、力量组件及契约测试 |
| 前置主睡眠／原工作组 → 28 日同协议个人参考及原组位次数 → 暴露和结局适用性 → MetricResult／完整报告对象 → 共同观察 | 睡眠区间并集、`period_statistics`、`strength_facts`、`test_product_body_conditions` | 无睡眠—次数预声明比较的逐场分母、分组原值、中位数差及反例 | `analytics/sleep_strength.py`、`workflows/multi_period.py` |
| W1／W6 问题 → 确定性结果 → 已审核子主张及原文定位 → 原依据／当前状态 → 说明展开 | `question_sources`、审核／许可／冲突收据、`test_followup_report_evidence` | 急性睡眠研究与个人三周次数的适用性未分项核对 | `knowledge/sleep_strength.py` 及原问题证据流程 |
| 本期／多期事实 → 同一计算定义 → 同一用途 → 正文／小阅读／完整对象 → 周月及下载 | `create_report`、`compact_multi_period`、按需明细、异步作业；`test_report_daily_reading_projection`、`test_product_repair_trajectory` | 新主线尚未进入正文、阅读投影及可点击原记录 | `period_report.py`、`report_objects.py`、复盘页面 |

本轮验收工件位于 `artifacts/sleep_strength_20261130/`。阶段 1–4 的实际结果、逐文件变化、来源用途及待审清单在本节续记；合成正确性不授予人体因果或新训练处方权限。

Phase 1 的明确观察窗为 `2026-11-01 00:00`—`2026-11-22 23:00 Asia/Shanghai`，报告多期显示窗可能更早，但只有六场实际训练进入主线分母。六场为 11/3、6、10、13、17、20 的18:00，单边30kg、原首工作组、实际RIR2。前28夜通过正常JSON入口导入，睡眠身份、事件起止、声明及可见时间独立；期待标签不传入分类函数。较短组 `[9,8,10]` 与典型组 `[10,11,10]` 的中位数为9/10次，差−1次，11/17睡355分钟仍做10次。反向三周 `[10,10,10]` 中两夜较短也均10次，不解释为睡眠造成停滞。[修改前四份正文](../artifacts/sleep_strength_20261130/baseline-reports/receipt.json)保留主线缺失；[无知识服务的四份正文与独立复算](../artifacts/sleep_strength_20261130/reports-no-knowledge-r2/receipt.json)证明事实照常可答。逐夜前置参考及手算分位数见 [纵向方法](master_science.md)。

Phase 2 沿既有检索、审核、权限和冲突机制添加一个固定公共问题 `SLEEP-STRENGTH`，不发送个人记录或额外调用模型。最初将新用途加入W6发生预算回归，原回执保留；最终将新问题单列，原W6的命中主张、限制、冲突及答复状态精确不变。新问题的睡眠测量、急性研究暴露、目标力量结局三个子主张由缺失到完整来源说明，实际7个唯一原文段，沿用6段检索加6段本地补充预算。[原文定位、用途与前后收据](../artifacts/sleep_strength_20261130/knowledge/final/source-context.json)、[旧行保护](../artifacts/sleep_strength_20261130/knowledge/final/preservation.json)。个人配对由原始数据自证；来源上下文完整仍不授予个人因果或数值处方。

原文为 Craven 等2022，DOI `10.1007/s40279-022-01706-y` 的既有CC-BY版本，精确版本 `R4:fulltext:89f5d4c3f1608f83a09b:jats-owned-text-1.4.1`。核对摘要纳入标准（段2）、任务分类表1（段22）、力量结果（段55）和表5（段56）：急性24小时睡眠干预及其对照不能等同个人历史分位；单次最大力与多次力量耐力不同；上肢18个结局的−1.63%、95%区间[−3.30,0.04]不能套用总体效应解释个人三周次数。另复用既有睡眠事件与覆盖主张的三个原文段。新增用途为 **AI辅助内容／适用性审核**，独立专业审核待核，无新增数值候选权限。完整原文留本地，只发布合法定位、哈希及已获准说明。

Phase 3 的正常入口为「力量→开始训练→添加动作→上斜史密斯卧推→历史／建议」与「复盘→周月复盘→生成当前周期复盘」。训练组件展示最近两场及更早历史、实际RIR/边界、签发时冻结的身体值与自身签发时刻；训练中更新单列。周／月各有本期及多期观察范围，点选一句观察后才读取其完整冻结原组、睡眠修订、个人参考与证据收据。普通正文从计算对象直接生成；完整原文定位和审核元数据仅入依据／审计投影。零时长本期不借用前一天；图中缺日／缺期断线，来源估计只显示实际发布点。

逐字段落点没有只挑睡眠：正常流式ZIP合成导入761条、0错误，原57项正常事实入口均回归。逐项页面、单位、聚合、问题、真实报告系列和具体限制见 [57项实际落点](../artifacts/sleep_strength_20261130/field-locations-r2/field-locations.json)。该核对暴露并修复了运动心率仅在单指标页可见、报告遗漏的问题；复用真实Workout半开区间及显式运动情境，不把所有心率改名为运动心率。其他指标保持现有适合的描述／模型／规则层级，未引入新训练算法。

[血氧干扰前后对照](../artifacts/sleep_strength_20261130/oxygen-decision-comparison.json)在修改前源码和本轮源码各走相同正常训练入口。注入与原规则无关的SpO₂后，整份决策组逐字段相等；跨源码的选项、候选负荷、次数、原组位、可操作性及理由也相同，实际有可操作的34kg×8、RIR2选项，并非空候选相等。建议仍按原身份冻结，没有重复签发副作用。

本轮来源追加只在独立公共库备份验证，默认 `.local/knowledge` 与运行中的8501服务保留。以后发布时，已验证的幂等安装命令为 `.venv/bin/python -m tools.sleep_strength_knowledge --root <公共资料库副本> --output <新收据目录> --apply`；工具核对现存原文版本／哈希／权限，不获取新网络资料。正常入口完整验证使用该独立资料库与合成健康库，不要求用户新建计划或执行行动反馈。

逐文件变化：`analytics/sleep_strength.py`定义预声明比较及分母；`science/state.py`核对主睡眠声明、精度及未知历史可见性；`body_metrics.py`复用运动心率筛选；`workflows/multi_period.py`统一多期／本期事实与原协议；`knowledge/topics.py`、`knowledge/sleep_strength.py`及`workflows/reports.py`贯通知识问题与收据；`knowledge/frozen_reading.py`按当前权限只读投影原文；`period_report.py`生成正文；`report_objects.py`存小阅读及完整对象；`training/current.py`保存签发阶段；`ui/training_bridge.py`和力量组件呈现历史与身体，并用资料权威修订而非检索日志判断过期；`ui/review_page.py`按需打开原事实及缺测轨迹。新增验收、检索回放和浏览器工具均在`tools/sleep_strength_*`，不另建报告存储或分析数据库。

Phase 4 的最终功能结果：四份正常服务报告均完成独立分位数／中位数复算、原对象重开和完整审计离线还原，[最终正文与收据](../artifacts/sleep_strength_20261130/reports-final/receipt.json)保留各自观察窗及本期分母。真实Chromium在最终源码上完成周报5项、月报及训练8项，共 **13/13**，零JavaScript错误，源码前后哈希完全相同；[浏览器原回执](../artifacts/sleep_strength_20261130/product-browser-r8/results.json)、[训练签发身体页面](../artifacts/sleep_strength_20261130/product-browser-r8/training-issued-body.png)、[点选11/17原组与睡眠](../artifacts/sleep_strength_20261130/product-browser-r8/week-selected-training-and-sleep.png)。后来的999次更正不会替换旧报告10次或旧下载。新增来源撤销／许可UI实测区分科学状态与展示权利：科学撤销保留历史；当前原文权限拒绝时隐藏原文并停止提供包含该原文的完整审计原包，存储对象、原包及普通正文下载均不重写。

可直接阅读冻结下载原字节：[六场周报](../artifacts/sleep_strength_20261130/reports-final/six-session-week.download.md)、[六场月报](../artifacts/sleep_strength_20261130/reports-final/six-session-month.download.md)、[三周均10次周报](../artifacts/sleep_strength_20261130/reports-final/three-identical-week.download.md)、[对应月报](../artifacts/sleep_strength_20261130/reports-final/three-identical-month.download.md)。[逐份下载哈希](../artifacts/sleep_strength_20261130/reports-final/frozen-downloads.json)与冻结正文及报告收据一致；同目录不含`.download`的阅读文件额外带一个结尾换行，单独标明，不把其文件字节冒充冻结下载。

| 问题 | 已实现并运行 | 仅描述／保留既有接口 | 独立审核／人体效度待核 |
| --- | --- | --- | --- |
| 1 身体与力量纵向分析 | 同条件原组位睡眠配对、每夜个人参考、全部分组及原值、反例、本期／多期分母；57指标实际落点 | 实际次数没有经核验个体关联方法，保留可复算描述；问题2、3、5、6沿原算法 | 主睡眠声明的真实设备可得性、测量误差与目标幅度、个人因果和时间外效度 |
| 4 科学知识进入分析 | 固定公共问题、3项来源子主张、S0–S6实际收据、许可／冲突／撤销和当前阅读限制 | 沿用原LLM授权与事实核验；本轮外部模型调用0。原21题共同条件词项回放未改善，不冒充远程E | 7段精确原文的专业用途审核、独立专业答案Gold和未标注语义裁决 |
| 7 三入口统一呈现 | 最近两场与签发身体值、训练中身份、异步周月、本期／多期、原句点选、小阅读与完整冻结、同正文下载 | 不新增打卡、通知或综合分数；老报告按原载荷阅读及下载 | 真机Safari、软键盘、实体设备及普通个人硬件性能；未做新性能达标声明 |

[23份待审材料](../artifacts/sleep_strength_20261130/independent-review-material/reviewer-material.json)隐藏已有期待标签，含21个已暴露开发任务和2个合成个人描述，另附[未签名审核表](../artifacts/sleep_strength_20261130/independent-review-material/unsigned-review-form.json)与单列AI／软件键。它是提供给独立人员的材料，**新增独立分母仍为0**；没有代理或模型为自己签署专业审核。原15题E的35.33%／14.44%、已暴露85.33%／72.22%和本轮21题共同条件词项52.456%／37.745%各自保留，[历史复算](../artifacts/sleep_strength_20261130/knowledge/historical-e-recomputed.json)、[本轮共同条件逐题结果](../artifacts/sleep_strength_20261130/knowledge/common-condition-comparison.json)。本轮词项可答最小合同2/14，12题过度拒答，正确拒答7/7，越权数值授权0；未重跑远程E，不能宣称其召回或答案质量提高。

核心复现命令（均为独立合成库／公共资料库副本）：

```bash
TMPDIR=/home/sn_maozhifang/healthzip-goal-validation-20261130/tmp .venv/bin/python -m tools.sleep_strength_acceptance --output <新输出目录> --knowledge-root <已安装公共库副本> --require-mainline
TMPDIR=/home/sn_maozhifang/healthzip-goal-validation-20261130/tmp .venv/bin/python -m tools.sleep_strength_acceptance --output <新字段目录> --field-locations
LD_LIBRARY_PATH=/tmp/healthzip-browser-libs/extracted/usr/lib/aarch64-linux-gnu PLAYWRIGHT_BROWSERS_PATH=/tmp/healthzip-browser-bin .venv/bin/python -m tools.sleep_strength_product_browser --knowledge-root <已安装公共库副本> --output <新浏览器目录> --temp-root /home/sn_maozhifang/healthzip-sleep-strength-validation/browser-tmp
TMPDIR=/home/sn_maozhifang/healthzip-goal-validation-20261130/tmp .venv/bin/python -m pytest -q --junitxml=<新验证目录>/full.xml
.venv/bin/ruff check src app.py tests tools/sleep_strength_*.py
node --test tests/training/strength_picker_events_check.cjs tests/training/strength_calendar_keys_check.cjs
```

浏览器早期缺运行库、驱动等待及磁盘失败均保留；仅本轮8个新建合成临时目录移至`/home`，[迁移清单](../artifacts/sleep_strength_20261130/browser-temp-relocation.json)可查，没有删除用户或历史工件。两次在最终复核发现实质缺口后中止的全仓初跑、首次报告边界失败及W6预算回归也保留。第三次全仓发现旧测试通过`training_bridge.Path`依赖已移除的未使用导入，尚未进入业务断言；测试改为直接导入`pathlib.Path`，全部原断言保留，[失败](../artifacts/sleep_strength_20261130/bridge-failure.txt)与[该文件26项复核](../artifacts/sleep_strength_20261130/bridge-final.txt)分别留存。上述中间运行不累加为最终通过数。

最终全仓为 **2,788 passed、0 failed、0 errors、0 skipped**；204个文件分为4个独立进程／临时库／缓存，每个收集用例与文件均只执行一次。各分片为831、705、554、698项，pytest墙钟分别268.26、141.07、253.53、176.87秒；没有将分片时间相加充作端到端延迟。仅1条既有`record_property`与JUnit xunit2不兼容警告，原样保留。**607份实现、测试、资源、工具及配置输入运行前后SHA-256一致**，并与最终浏览器受验源码一致；5份用户PDF原哈希保留，实际分支／HEAD未变。[最终汇总与逐分片引用](../artifacts/sleep_strength_20261130/final-validation.json)、[完整分配](../artifacts/sleep_strength_20261130/final-shards.json)、[运行前输入](../artifacts/sleep_strength_20261130/full-r4-inputs-before.json)、[运行后输入](../artifacts/sleep_strength_20261130/full-r4-inputs-after.json)、[Ruff](../artifacts/sleep_strength_20261130/ruff-final-after-fixture.txt)、[JavaScript 7项](../artifacts/sleep_strength_20261130/js-final.txt)。变化仍留在本地工作区，未提交、部署、推送、合并或重启生产服务；独立专业审核及人体有效性仍按上表待核。

在 `feat/healthzip-product-redesign` 的 `4937b230c48ffe24ac2cfaae92696a6d35e360be` 上实施，父提交 `84721cc159b589608ffce2866c891b6dfb73d843`。开始时没有已跟踪修改；原五份未跟踪 PDF、私人数据库与运行中的 8501 服务保留。初始状态见 [initial-state.json](../artifacts/product_20261130/initial-state.json)。仅隔离合成健康库与公共文献副本用于本次验收；没有调用外部健康模型或部署。

## 四个直接阅读的交付入口

1. [从过去的「胸 A」复制到今天并把第二组 9 改成 10：真实浏览器视频和截图](../artifacts/session_copy_20261130/demo.html)。最终训练浏览器为 `after-r6`，含来源场次、丢回执重试、双击、草稿恢复、来源跳转及已有训练的两种选择。
2. [固定周报](../artifacts/product_20261130/reports/trajectory-final-r4/week-progressing.md) 与 [固定月报](../artifacts/product_20261130/reports/trajectory-final-r4/month-progressing.md)。这些是通过实际报告服务生成的合成正文，默认 8 个日历周与 6 个日历月。
3. [三条同环比、不同历史轨迹的实际结论对照](../artifacts/product_20261130/reports/trajectory-final-r4/comparison.md)。周报与月报各三份；月内有多场真实合成训练分布，不是将周标签改成月标签。
4. 本文后续记录本轮回归、速度、失败及受验源码；原始证据集中于 `artifacts/product_20261130/`。历史回执与中间失败均保留，不累加测试数量。

## 实现与可查证的要求

| 要求 | 实现与证据 |
| --- | --- |
| 从选中的历史场次复制 | `TrainingService.copy_session` 以明确场次 ID 读取其冻结动作定义、条件与逐组安排。既有训练事件承载单个原子命令，稳定请求 ID 和确定性子 ID 防止重试重复；未增加数据库表。`test_session_copy.py` 与真实浏览器核对同一天另有其他训练仍复制准确来源。 |
| 当地今天、进行中训练、独立草稿 | 工作区时区决定当天。有进行中的训练时可继续或另开副本；旧草稿保留。新行的完成状态、努力、质量、个人体重与时间不继承成实际完成。来源场次及每组修订可查。`test_session_copy.py`、`test_multi_period_boundaries.py` 核对原子回滚、并发幂等、零完成增量和跨周完成日期。 |
| 撤下人工行动流程 | 默认总览无当前行动卡，复盘无行动复评标签，问题无保存/执行表单；W4 默认不加载行动对象。旧行动入口只读，旧表及冻结报告原样保留；显式 `legacy_actions=True` 支持旧独立分析。`test_product_report_contract.py`、旧行动专项保留兼容断言。 |
| 无目标也能生成 | 新报告仅组装本期事实、适用问题与一批多期原值；不运行旧行动工作流。生成、预览、阅读和下载不建行动或待办。真实空库 AppTest 与生成前后 SQL 计数核对。 |
| 固定五栏 | 本期主要发现、力量训练怎样变化、身体状态怎样变化、共同观察与反例、下期关注。Markdown、手机阅读、图及完整明细来自同一冻结 `multi_period.fact_id`；RAG 只提供适用的说明和理由。模板及比较算法身份进入缓存。 |
| 多期与个人参照 | 按本地日历分配一批可见原值，默认含本期 8 周/6 月，可调。上个可比窗口用相同已过日历长度；个人参照严格在本期开始之前。每期显示完整/部分、可观察天数、训练场次/工作组、实际日期和频率分母。 |
| 环比不能替代轨迹 | 固定日历半段并按时间列出全部相邻升降；有一次明确转向时分别写出两段真实日期。没有扫描候选窗口挑最大变化，也不使用首末差或全期斜率替代中间过程。`test_multi_period_product.py` 包括同为 11→10 的三种轨迹、中点和偏离中点的转向、低频、缺周及单月单场低值。[相同 RHR 60→64 的两份真实完整报告](../artifacts/product_20261130/reports/body-counterexamples/comparison.md)另验证历史范围与逐步抬升的区别。 |
| 同任务力量 | 复用 `ordinary_review` 和 `daily_identity`；按器械/设置、动作定义、负荷口径、组类型及原组位匹配，再按可比负荷分开。全部场次、全部原组位保留，重复同场实例不强行配对。点选图中的实际训练点直接读取该冻结场次的各组；后来更正不会替换原值。缺 RIR 仍能展示次数，但不认定相同努力。加重减次单列实际变化，不转为个人精确 1RM 或退步。 |
| 身体原语义 | 复用既有 `_points`、`_daily_summary`、睡眠事件和有效日统计。RHR 与普通心率分开，SDNN 身份门禁保留；月值来自底层有效日，不平均周中位数。来源、协议和版本分开，跨午夜/DST 按原事件计算。低频估计保留支持窗、重复发布/重叠；独立测量数保持未知。 |
| 共同观察、重复线索与反例 | 同场背景只冻结一次，每个实际组引用它；显示边界前的同场组仍保留，用于完整场次阅读和前置工作组数，周期完成量仍按实际时间裁剪。记录动作位置、先完成的工作组、睡眠结束、生理采样、疲劳实际日期与可见时间。分别标记同日、实际发生在练前及练前已知。相邻配对列分母、日期、原组引用、RIR 缺项、前置组数与反例，不作原因排序或个人疾病/损伤推断。[四场夹胸的实际周报](../artifacts/product_20261130/reports/repeated-clue/week-report.md)和[独立预期回执](../artifacts/product_20261130/reports/repeated-clue/receipt.json)核对：3 对相邻场次中，2 次较低且此前推举组更多，另 1 次组更多但未降低；支持日期 11/14、11/28，反例 11/21。 |
| W6 与报告期分开 | 周内至多 7 个唯一配对日仍显示共同原值；另用同一截止前预先固定的近 8 周探索范围，注明实际配对日。原模型至少 10 个可比日期及其余诊断不降低；设备/协议、睡眠来源、条件和 6 小时时段分别报告。只调整经过时间，不能声称已控制训练、压力或感染。 |
| 合成关联验证 | [验证回执](../artifacts/product_20261130/association/synthetic-validation-r2.json) 覆盖正、负、零、时间混淆、缺测、未知协议和来源冲突。`simulation_only` 仅证明程序识别指定条件关联或降级；未验证人体效度、个人预测误差或训练处方。 |
| 历史可见性与冻结 | 新固定报告统一 as-of 截止，不能借用后来资料。第 5 周事实/正文冻结后加入后续训练、源修订、更正、删除和日期移动仍不改写旧报告；原内联旧报告与引用格式可读。`test_multi_period_product.py`、`test_product_report_contract.py` 和既有历史修订专项。另有[从仅 5 场真实合成历史冻结后实际插入第 6 场](../artifacts/product_20261130/validation/week5-week6-replay.json)，旧完整载荷和正文保持逐字节/字段相等。 |
| 小阅读与完整审计 | 正常打开读取小型冻结阅读对象；原始组、身体修订、背景、资料与算法身份按需读取，完整审计可离线精确还原。显式再次生成复用内容仍有独立报告 ID。跨工作区、授权/审核修订、并发清空及旧冻结回归纳入本轮检查。 |

## 资料、用途与仍有限制的内容

沿用已取得的合法全文与已审核用途；本轮没有新增或重分发文献全文。最终真实浏览器使用实际公共知识库的独立 SQLite 备份，验证正常入口检索、生成正文、下载及引用；包括两条直接 RIR 预印本主张、方法边界和来源版本。单纯命中备份库、主张数量或模型可解释性均不作为充分证据。

自然语言“下期关注”支持核对相同任务、来源和实际记录，不转成任务或打卡。原说明中的行动依据继续只在适用用途下提供说明；存在局部冲突时仅限制对应主张及前提，独立说明保留。资料撤销、授权变化与旧报告当前状态展示继续使用既有门禁，历史字节不重写。

当前设备的个人误差、个人 RIR/e1RM 准确度、精确负荷处方、部分设备通知/腕温/呼吸协议以及人体变化效度仍受 [现有内容缺口](followup_knowledge_content_gaps.md) 限制。公共通用方法不能建立这些个人效度。没有虚构年龄、病因、精确换算或因缺资料提高模型温度。

## 最终回归与源码

最终受验源码为 `e884f1fc352cbda185859e44d4cff90c240c8e14`：产品核心 `c307da5`，切页保留比较范围 `edebf08`。完整隔离快照覆盖 566 个源码、测试、资源、工具和配置文件。**2,655/2,655 项通过，失败、错误和跳过均为 0**；运行前后源码哈希相同。原 2,591 项和本轮专项不累加。[完整结果](../artifacts/product_20261130/validation/full-final-r5/results.json)、[源码与验证汇总](../artifacts/product_20261130/validation/final-source-validation.json)、[Ruff](../artifacts/product_20261130/validation/ruff-final-current.txt)与 [6 项 JavaScript 检查](../artifacts/product_20261130/validation/js-final-r3.txt)。

最终真实报告浏览器为 [r14](../artifacts/product_redesign_20261130/report-browser-r14/browser.json)：周/月共 16 项场景检查，原生点选查看各组、清空点选事件与缩放/滚动后继续阅读、当前库更正为 999 后仍显示旧冻结记录、四次真实下载、范围调整、指定历史版本重开、六宽度和零行动/反馈写入。另有 [自定义 6 周后台切页检查](../artifacts/product_redesign_20261130/report-pending-navigation-custom6-r1/receipt.json)，证明同一 Future、相同范围和一份最终报告。

早期全量失败原样保留：旧默认工作流断言按本轮取消流程改为显式旧工作流兼容验证，权限/旧冻结/缺对象拒绝断言保留；周一夹具补充本周实际记录；无序 SELECT 断言改为查询明确对象 ID。没有删除失败测试或降低科学门槛。

## 剖析与性能记录

新报告初始诊断使用原 `100,001` 条健康记录、`10,000` 训练组，未改变未知条件或时间分布。带 cProfile 的完整诊断为 118.250 秒，仅用于定位，不能当作正式冷样本。多期阶段 39.830 秒，其中逐组背景反复解析时间 9.945 秒；本期事实 35.380 秒、问题与知识 24.467 秒，完整冻结存储也有成本。详见 [初始剖析](../artifacts/product_20261130/performance/profile-initial/generation.json)。

以相同原记录成对核对背景：提前解析并排序结束时刻、二分查严格早于本组的界限、累计工作组数，仍保存每个此前组引用。5 次未插桩成对阶段中位 **2.158 → 0.124 秒**，全部 10,000 条输出精确相等；这不是整份报告提速比例。[成对原始计时及身份](../artifacts/product_20261130/performance/context-stage-paired-final.json)。普通力量问题分组减少重复 `daily_identity`，另有 [精确等价与阶段计时](../artifacts/product_20261130/association/strength-grouping-profile-r2.json)。

完整正式计时另列两年个人、100k/1m 健康记录加 10k 训练组，以及真实浏览器生成/下载/重开。冷/热、进程状态、OS 缓存、源码、完整输出、原始表哈希、30 次热样本与预算分别报告。旧 r12 摘要 SELECT 及 as-of 语义保留；原 r11/r12 数字不充作本轮成绩。

## 浏览器正式速度与未达标项

最终六档使用 `e884f1f` 对应的当前产品文件，全部正确性核对通过、源码在运行中不变；每档/周期独立应用进程，1 次冷生成、30 次热生成、1 次冷重开、30 次热重开。详细图点、下载字节、报告身份、进程树/RSS/CPU 与未舍入门禁见[最终浏览器汇总](../artifacts/product_redesign_20261130/performance/final-navigation/browser-final-summary.md)。

| 原始夹具 | 周报冷生成 / 月报冷生成 | 热生成 P95 周 / 月 | 热重开 P95 周 / 月 |
| --- | --- | --- | --- |
| 两年个人 | 6.911 / 8.816 s | 1.607 / 1.675 s | 0.529 / 0.576 s |
| 100,001 条 + 10,000 组 | 80.874 / 80.870 s | 1.594 / 1.583 s | 0.615 / 0.602 s |
| 1,000,001 条 + 10,000 组 | 129.965 / 242.159 s | 1.739 / 3.483 s | 0.822 / 1.561 s |

**速度仍有 6 个失败门禁**：四个压力完整冷生成超过 15 秒；百万月报热生成 P95 超过 3 秒，热重开 P95 超过 1 秒。未把这些列为达标。各档冷重开均在 3 秒内。正确性通过不等于速度通过；热点是相关事实/问题计算、多期原始点处理和完整冻结，不以后台作业启动或预取命中冒充完成。

[后端完整服务、原始依赖与离线审计](product_backend_performance.md)独立记录操作边界、原始阶段、冷/热样本和早期 UI 源码差异续测。浏览器旧轮次的失败、驱动同步问题、原生点选问题、窄表格以及自定义范围切页反例均保留；最终分别由 r14、custom6-r1 和 final-navigation 收口。

后端六档也已收齐：每档保留 1 次冷生成、30 次热生成和 31 个独立报告版本，冷打开与 30 次热打开另测；八张原始表、实际依赖原值及导出包离线重建全部精确一致。[最终服务结果](../artifacts/product_20261130/performance/backend-final-six/final-results.json)和[六档依赖核对](../artifacts/product_20261130/performance/backend-final-six/raw-dependency-checks.json)保留全部样本。后端另有 **4 个冷生成门禁失败**；热生成与打开门禁均通过，不能替代上述浏览器成绩。百万月后端完整冷调用为 242.189 秒，热生成 P95 为 0.399 秒；包含反复保存完整证据的控制器墙钟为约 41.4 分钟，不是报告服务延迟。历史 UI 源码门禁失败仍保留，最终计算、正文、冻结与读取依赖已逐文件核对。

## 运行范围

共享 aarch64 宿主；OS 缓存保留，其他宿主负载不可控。功能检查、插桩剖析、正式计时分别记录。测试期间根分区 `/tmp` 空间耗尽，失败回执保留；新测试/SQLite 临时文件转入 `/home` 专用目录，只移动本轮生成的临时副本，没有删除旧夹具或用户文件。

实际浏览器为隔离 Chromium；六宽度截图/交互及 AI 直接目视不等于实体 iPhone、Safari、软键盘、独立专家、普通个人硬件或人体有效性验收。8501 的旧进程没有重启；本轮源码和隔离运行版本与该服务分别记录。代码交付不代表部署。

大于 5 MiB 的计时 JSON 保留原始文件在本机；发布相邻 `.json.gz` 无损存档，解压 SHA-256 与原始字节一致。详见 [归档清单](../artifacts/product_20261130/publication-archives.json)。私人数据库、公共资料全文及含原文的完整审计包不发布。

本轮交付文件、四个阅读入口、受验源码、原 PDF 保留状态与 8501 进程核对见[最终发布检查](../artifacts/product_20261130/validation/publication-scan-final.json)。交付证据提交只增加或更新本轮文档和合成工件；受验产品、测试与工具仍与 `e884f1f` 完全相同。历史失败日志保留原字节，包括其中的尾随空白。
