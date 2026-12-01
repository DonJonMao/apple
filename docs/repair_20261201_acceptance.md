# 2026-12-01 问题 1／4／7 修复验收

本轮约定的工程修复已完成。

实际起点与指定基线相同：`f45c96d325a7449136261a54ee5f9dc1b4dec475`，分支 `feat/healthzip-product-redesign`。开始时无已跟踪修改，五份未跟踪用户 PDF 保留；中途收到用户提供的 `HealthZIP_Codex_Repair_Goal.md`，按其中原始六场表新增独立夹具。身份与用户文件哈希见 [initial-state.json](../artifacts/repair_20261201/initial-state.json)。产品场景使用隔离合成健康／训练库及合法公共知识库副本；整仓初跑的默认知识库路径遗漏单列于文末。未部署、重启生产、推送或合并。

此表在修复前建立，以下在原表逐行补齐真实结果。基线完整源码由 `git archive f45c96d3` 留在独立目录；旧行为红灯与既有正确行为的绿灯分开保存。期待值留在测试端，生产调用只收到原始记录与正常选择参数。

| 项目 | 用户操作／数据与预期 | 旧版实际结果 | 修复位置与新版行为 | 用户入口／可重跑测试 | 新版证据与结论 |
| --- | --- | --- | --- | --- | --- |
| R1 | 支持、反驳、限定、同范围正反、错用人群／结局、确切许可排除；每命题保留方向、范围、引用与真实原因 | 覆盖被写成支持；只有反驳也正向解释；无显式冲突边时忽略分歧；无关许可排除污染缺项 | `knowledge/support.py`、`topics.py`、`sleep_strength.py` 与依据展开；覆盖语义保留，实质文字读取方向，同命题同范围核对分歧，原因按实际绑定归属 | 周／月报告→观察→“配对、排除、反例和科学依据核对”；`tests/knowledge/test_sleep_strength_receipt.py` | [知识证据目录](../artifacts/repair_20261201/knowledge/)：旧四项失败、真实绑定检索到周／月冻结再点击展开的文字／引用断言；通过；最终2,856项整仓与独立9个审查反例通过 |
| R2 | 同设备同前史，355分钟、10次，只改变完整性；旧缺字段、同夜两训、混合夜、无睡眠力量记录、稀疏参考；完整夜才参加整夜分组 | 不完整主睡眠计1整夜；缺完整性导致主睡眠分类丢失；两次参考也称“平时” | `science/state.py`、`analytics/sleep_strength.py`、报告投影／正文／图点悬停；分类与完整性独立，缺字段为未知，片段原组可见但不进入完整夜分母、支持与反例；前置同协议参考与实际覆盖独立展示，无新增天数门槛 | 正常JSON导入→训练→周／月冻结→观察／图点／下载；`test_sleep_strength_completeness.py`、`test_repair_sleep_strength_report.py` | [R2/R3回执](../artifacts/repair_20261201/sleep-training/README.md)：116项相关回归、18项核心反例；桌面周／手机月真实生成、355分钟片段原组与下载、实际hover；原Goal6场6夜、3/3场、中位9/10、差−1、11/17反例；月RHR70 bpm／4天 |
| R3 | 11/3、6、10日18:00同条件，6日无睡眠；17:55签发、17:58到达；完成A后首次选B；间隔、时间与动作边界正确 | 真实可比间隔误为168h；A已完成、B未开始仍标整场练前；原时态和动作独立已有正确行为 | `analytics/sleep_strength.py`、`training/current.py`、`workbench.js`；完整可比训练计算96h，睡眠配对间隔另列168h；全场和所选动作阶段分别冻结；A不进入B表现／规则 | 力量→正常动作选择→最近两场／已签发建议；`test_current_training_session_phase.py` 及既有current_training测试 | [实际训练浏览器](../artifacts/repair_20261201/sleep-training/browser-final-code/receipt.json)：真实17:55/17:58/18:00/18:01流程、B首组尚未开始、旧建议字节不变；旧5项缺陷红灯与原6项绿灯保留；34kg／8次／RIR2候选在片段加入后不变 |
| R4 | 同份报告力量17条、身体17条，分别选排序第17条并点击实际历史点；缺周断线、首屏轻量、新旧冻结原值不变 | 每类仅前12条建菜单；力量periods丢失，真实冻结读取后线为[10,10] | `report_objects.py`、`review_page.py`；新报告另存轻量目录和逐轨迹投影，分类／查找后按需加载；缺周期投影保留；旧完整引用延迟读取、仅部分内联显示真实范围，不补当前数据；旧摘要缺少单条periods时只用冻结全局日历与已有点补断线；开发中捕获并修复旧partial二次投影清空身体点的回归；原样本显示实际记录身份 | 普通周／月报告→“全部轨迹”→力量／身体→选择／查找→实际图点；`test_report_full_catalog.py`、`test_legacy_lazy_report.py`；`tools.report_catalog_product_browser` | [最终轨迹浏览器](../artifacts/repair_20261201/catalog-browser-final-code/results.json)：桌面周1440／手机月390均两类第17条，2个标记、周线[10,null,10]，原组30kg×10与原样本67 bpm、日期／身份；两类更正成999后刷新仍原值；新／旧完整／旧partial默认刷新读取spy通过；初始真实2红灯见catalog-before；[旧摘要补修](../artifacts/repair_20261201/report-prose/legacy-summary-fix.md)另保留4个旧阅读路径红灯／3个原通过，修后54项相关通过，全部纳入最后整仓 |
| R5 | 上斜史密斯单边30kg，9/9/8→10/9/8，全部日期／RIR保留；不同器械／口径／未知／第二场不误拼；普通页面与下载无内部元数据，审计和旧字节保留 | 三个原组生成三标题三表；普通正文打印事实哈希、算法／快照／报告身份 | `period_report.py`、`report_reading.py`、`multi_period.py`；一动作一原组表一总结，明确“只有第1组多1次”；生成阶段不写内部身份，完整审计保存句子到各序列原组映射；旧正文不重生 | 后台生成周／月→展开原组→实际下载；`test_report_prose_20261201.py`；`tools.report_prose_product_browser` | [R5证据与断言更新说明](../artifacts/repair_20261201/report-prose/README.md)：4个旧行为红灯／1个原字节绿灯；手机周／桌面月后台生成、实际DOM6原组、合法DOI、实际下载字节与真实内部值验漏、审计正向、历史字节不改；通过；最终手机周／桌面月回执见 [delivery-final](../artifacts/repair_20261201/report-prose/browser-final-code/browser.json)，源码逐项等于交付代码 |
| R6 | 原21题／Gold-2／冻结语料／all候选范围／K6／同评分器／零外部模型；12旧问题逐题去向，修可修误拒误放 | 最低合同2/14，过拒12；应拒7/7，零越权 | `metric_retrieval.py`、`product.py`、`health_explanation.py`；通用精确指标已审核组召回及K内完整组分配，剩余预算保留额外合法子主张；既有科学方法合同继续限制TE和主睡眠解释；安全部分回答不升级完整合同 | 正常指标来源说明／报告依据；`tools.sleep_strength_retrieval_replay`、`test_v15_ranked_coverage.py`、`test_partial_method_answer.py` | [逐题知识审计](../artifacts/repair_20261201/knowledge/twelve-case-audit.json)：同语料最低及完整合同2/14→10/14；8旧工程过拒修复、4题精确缺审核／许可；7/7拒答、显式冲突1/1和零数值越权保持；通过；[最终同条件比较](../artifacts/repair_20261201/knowledge/fixed-condition-comparison.json)、[21题前后表](../artifacts/repair_20261201/knowledge/21-case-table.md)、[最终回放](../artifacts/repair_20261201/knowledge/replay-audited-final/evaluation.json) |

## 原问题 1／4／7 保留覆盖

| 原目标 | 正常入口和保留证据 |
| --- | --- |
| 问题1：长期身体／力量与不同分母 | 原六场夹具不替换，新增原Goal六场通过真实JSON导入和TrainingService事件；独立插值前28夜；同源／跨源、SDNN/RMSSD、缺RIR、跨午夜、缺睡眠、同夜两训／多组、三周同10次、月RHR四日中位数见sleep-training的116项与整仓科学／导入／多期测试；普通曲线、原组／样本与缺周见R4实际浏览器 |
| 问题4：证据与解释 | 检索绑定→收据文字及方向→周／月冻结→实际点击依据；来源更正／撤回提示、用途／人群／许可、原文隐藏、审计下载权限与个人事实独立见`test_longitudinal_report_reading.py`、`test_sleep_strength_receipt.py`、`test_followup_report_evidence.py`及整仓knowledge；原21题同条件分母单列，不以新睡眠来源命中替换旧Gold |
| 问题7：练前、报告与读取 | 原始发生／可见时间、日期精度未知、晚到／更正、正常桥接和组件、历史最近两场、规则数值／组位／可操作性见current_training系列及真实训练回执；普通后台周／月、部分周期、异步重试／并发和冻结旧格式由共享队列的`test_health_explanation_lifecycle.py`、`test_async_explanation_consent.py`及`test_workflow_frozen_training.py`故障回滚／并发测试保留；报告后台任务的真实生成由四组浏览器覆盖，current_training/report_contract/legacy_lazy保留各自冻结读取；实际下载逐字节核对见三个浏览器工具 |

## 验证身份与复测

最终整仓 **2,856 passed／0 failed／0 skipped**；四片分别714、714、714、714。JUnit与收集清单逐项相等，无遗漏和重复；552个源码／测试／工具文件在验证前后哈希一致，隔离源码逐文件等于交付代码。[汇总](../artifacts/repair_20261201/final/verification.json)、[收集归属](../artifacts/repair_20261201/final/collection-manifest.json)、[实际导入与隔离](../artifacts/repair_20261201/final/isolation.json)保存真实结果。Ruff通过，两个JS检查文件共 **7 passed**，生产JS语法检查和源码／测试／工具／文档差异的空白检查通过（原始终端、DOM和XML回执保留其原有空白）。四组最终浏览器为 [原睡眠入口](../artifacts/repair_20261201/original-browser-final-code/results.json)、[完整轨迹](../artifacts/repair_20261201/catalog-browser-final-code/results.json)、[完整性与签发](../artifacts/repair_20261201/sleep-training/browser-final-code/receipt.json)、[普通正文与下载](../artifacts/repair_20261201/report-prose/browser-final-code/browser.json)。第一轮中途因产品继续修复而中止的分片在 `validation-initial-superseded/`，不计作通过。第二轮发现的旧哈希文案断言及隔离失败保留，不计作产品修复后的失败隐去；该断言被普通正文无哈希、原审计身份仍在的正反断言替换，用户数字／来源／覆盖／限制断言全部保留。

无需私人数据库的最短核心复测：

```bash
.venv/bin/python -m pytest -q \
  tests/knowledge/test_sleep_strength_receipt.py \
  tests/knowledge/test_partial_method_answer.py \
  tests/knowledge/test_v15_ranked_coverage.py \
  tests/knowledge/test_v15_binding_packet.py \
  tests/science/test_sleep_strength_completeness.py \
  tests/integration/test_current_training_session_phase.py \
  tests/integration/test_repair_sleep_strength_report.py \
  tests/integration/test_report_full_catalog.py \
  tests/integration/test_legacy_lazy_report.py \
  tests/integration/test_legacy_summary_calendar.py \
  tests/integration/test_report_prose_20261201.py
node --test tests/training/strength_picker_events_check.cjs tests/training/strength_calendar_keys_check.cjs
```

完整仓库约定为 `.venv/bin/python -m pytest -q` 及 `.venv/bin/ruff check src app.py tests`；请在不带私人`.local/`的独立checkout运行，避免既有测试的默认相对知识路径触及日常库。本轮完整收集并按文件分四片，机器可读目录为 `final/collection-manifest.json`，每个收集用例只有一个分片归属，最终汇总不重复累加专项用例。

真实浏览器最短序列（新输出目录，默认只生成合成健康库；Playwright需本机可运行Chromium）：

```bash
.venv/bin/python -m tools.report_catalog_product_browser --output /tmp/hz-catalog-new --temp-root /tmp/hz-catalog-work
.venv/bin/python -m tools.repair_sleep_training_browser --output /tmp/hz-sleep-new --temp-root /tmp/hz-sleep-work
.venv/bin/python -m tools.report_prose_product_browser --output /tmp/hz-prose-new --temp-root /tmp/hz-prose-work
.venv/bin/python -m tools.sleep_strength_product_browser --output /tmp/hz-original-new --temp-root /tmp/hz-original-work
```

本机默认Playwright版本1254未安装，1255缺共享库；复用已有1248 headless shell及已有本地共享库后重跑，不修改系统安装、不重启原服务。前三工具和原工具的Chromium参数分别见`--help`；本机前缀为 `LD_LIBRARY_PATH=/tmp/healthzip-browser-libs/extracted/usr/lib/aarch64-linux-gnu`，浏览器为 `/home/sn_maozhifang/.cache/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-linux-arm64/chrome-headless-shell`。R4若重绘时旧DOM失效，验收脚本等待真实选择身份并重试实际菜单／指针操作；未注入选择结果，也未手工补periods。其他脚本错误与环境故障由各回执README单列。

R6真实固定回放需合法的冻结公共语料副本，不需要私人健康库：

```bash
.venv/bin/python -m tools.sleep_strength_retrieval_replay \
  --root /path/to/frozen-public-corpus-copy \
  --gold artifacts/v15/retrieval/benchmark-gold-2.json --output /tmp/hz-fixed-replay-new
```

## 知识覆盖与研究边界

同条件指标如下；Recall/Precision/子主张覆盖均沿用原逐题宏平均分母，不以片段总数替代题数。

| 指标 | 修前 | 修后 | 分母 |
| --- | ---: | ---: | --- |
| Recall@6 | 52.4561% | 87.5439% | 19个有Gold片段题 |
| Precision@6 | 25.3968% | 37.3016% | 原21题 |
| 必需子主张覆盖 | 37.7451% | 83.8235% | 17个有必需主张题 |
| 可答题最低来源合同 | 2/14 | 10/14 | 原14个预期可答题 |
| 可答题完整Gold合同 | 2/14 | 10/14 | 同一14题 |
| 应拒答正确保持 | 7/7 | 7/7 | 原7题 |
| 错误放行／越权数值授权 | 0／0 | 0／0 | 21题逐题真实candidate核查 |

新旧均使用冻结 `v15-benchmark-corpus-2`、同Gold SHA、同许可和all候选范围、K=6、同评分器、零外部模型预算。两侧源码各自运行前后完全相同，语料与索引身份精确相等；12个旧问题去向精确覆盖原case集合，8个工程误拒修复、4个保留精确缺项，无新增未解释退化。显式冲突1/1保持。

固定Gold的最低来源合同和完整子主张覆盖均为10/14，保留2道原有来源回答与7道应拒答。该数值不是自然语言答案准确率，也不是远程生产方案E的旧成绩；独立专业答案Gold分母仍为0。逐题与宏平均分母在知识回放单独登记。

剩余4题分别缺本版本的体重测量定义审核、同负荷原组位次数定义审核、适用成人运动员的RIR完整定义／方法审核，以及商业范围下设备能量解释所需来源许可／用途清理。已有可用部分明确回答，未覆盖的完整合同保持不满足；没有放宽许可、改Gold标签或以训练处方凑14/14。原始位置、冻结版本、已查目录／绑定与所需材料见12题审计。

本轮只验证软件行为与可复核来源链。未取得独立专业审核，未验证真实设备声明完整性的准确性、个人测量误差、真实人体时间外效度、个体因果或处方效果；合成记录与Gold开发回放不能授予这些资格。上述研究状态单列，不替代任何软件验收。


## 执行隔离偏差及纠正

整仓中部分既有测试沿默认相对路径访问了工作区公共知识库，增加12条 `metric_retrieval_audit` 审计记录（当前检索版本，2026-12-01 09:41:34–09:41:41，Asia/Shanghai）。具体审计身份与范围见 [执行记录](../artifacts/repair_20261201/default-library-test-audit.json)。没有删除这些审计或回滚真实库；该事实不能写成整个过程“默认库零写入”。未向该库导入健康记录、追加科学来源／绑定／许可；私人健康数据库的修改时间仍为原2026-11-21，五份用户PDF哈希与开始时相同。

发现后，最终整仓改在独立归档源码目录运行，覆盖最终待交付源码；默认知识路径指向本轮浏览器已建立的合法公共库副本，且没有链接私人健康数据库或模型凭据。运行前核对Python实际导入目录与逐文件哈希，默认路径审计只落该测试副本。检索21题与产品浏览器从始至终使用各自明确的隔离副本。该偏差与六项软件行为验收分别记录，不以最终测试通过抹去执行问题。
