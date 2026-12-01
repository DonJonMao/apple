# 2026-12-01 收尾修复验收

本轮约定的收尾修复已完成。

起点为 `d935f1d8b591a3efcb0322f797d731373bc74128`，分支 `feat/healthzip-product-redesign`。开始时无已跟踪修改，用户PDF与两份Goal文件均保留。实际身份和默认路径隔离见 `artifacts/final_repair_20261201/initial-state.json`。所有产品/回归测试从独立工作区运行；默认知识路径只指向已有合法测试副本，不读取私人健康数据库或模型凭据。

在修改前建立下列八行清单。最终证据在各原行追加，不以测试总数替代用户行为。

| 条目 | 正常入口／可区分输入 | 期望 | 旧实际 | 修改位置 | 新证据／用户看到的结果 | 结论 |
| --- | --- | --- | --- | --- | --- | --- |
| F1 同名动作实例 | 普通训练同场同目录A完成、B未开组；换器械、目标、撤销／修订 | 全场开始与当前实例开始分离；B只引用B实做；原历史和规则输入保留 | 同器械／另一台器械均误把A当成B实做；3项真实红灯 | `training/current.py`、`workbench.js`：按稳定场次／实例／组身份冻结实做；catalog范围症状门禁继续保留 | “本场训练已开始，当前这次上斜史密斯卧推的首组尚未开始”；B完成后仅引用B，全场A+B，旧签发不变。`test_final_same_catalog_instances.py`；[实例证据](../artifacts/final_repair_20261201/instances-bodyweight/README.md) | 通过 |
| F2 命题—方向—来源 | 同一claim支持A、反驳B、条件X限定C；另一来源反驳A | 逐命题文字、范围、完整性、来源定位一致；冲突不污染B/C | 一句并列多个方向／目标，A冲突污染B/C；3项真实红灯；独立换成同源两edge时，A/B定位都误含两页，另1红灯 | `knowledge/metric_retrieval._metric_claims`、`sleep_strength.py`、`topics.py`、`period_report.py`及复盘依据：每目标／方向／来源一行，绑定自身段／页定位随句保留，有值的人群／暴露／结局明确显示；来源说明单列；合法派生条件随收据冻结 | 支持A、反驳B、条件X限定C逐句绑定命题和出处，另一反驳A只改变A。`test_final_sentence_bindings.py`及[知识证据](../artifacts/final_repair_20261201/knowledge/) | 通过 |
| F3 徒手已知口径 | 徒手俯卧撑三组9/9/8→10/9/8及附重／辅助／0kg／未知对照 | 一张徒手原组表；不估受力、不把缺失改0；未知不误拼 | 已知徒手拆为三张“负荷口径未确认”表；3红灯，重复实例原行为绿灯 | `report_reading.strength_groups`、`period_report._strength_series_lines`及点选原组：沿用`bodyweight_no_external`且负荷None语义 | “徒手／无外加负荷”“只有第 1 组多了 1 次”；六条原组同表，日期／RIR/缺项及实际图点原组可查。`test_final_bodyweight_report.py`；[周月实际下载与回溯](../artifacts/final_repair_20261201/instances-bodyweight/browser-final/) | 通过 |
| F4 标准ZIP主睡眠声明 | 标准420分钟跨夜＋30分钟午睡；18:05旧报告、18:10睡眠页保存、新周月后台生成 | 有效已保存声明跨刷新／后台；420片段可追溯、24h可为450，完整夜贡献0；旧冻结不变 | 普通保存未接入报告，周／月2红灯；实际浏览器另发现缓存预览截止18:05丢新确认，补周／月2红灯；双浏览器保存落库顺序另1红灯 | 新增最小逐夜append-only保存关联`db/sleep_selection.py`；复用既有源修订validator；分析／配对／正文／轻量投影／详情共用冻结字段；报告专用版本依赖；点击生成用实际时钟；设置复用流式导入支持真实上传 | “事后确认的主睡眠片段：所选主睡眠记录到420分钟，整夜时长未知（用户声明）”；24h同源450、18:10确认、30×10/RIR2、完整夜0，旧下载不变。`test_final_sleep_zip.py`及[实际上传回执](../artifacts/final_repair_20261201/sleep-zip/browser-delivery/receipt.json) | 通过 |
| B1 稀疏参考 | 两夜300/500，当前340及边界350；0/1夜；另测250/550、当前310 | Q1=350、中位400、Q3=450；340低于Q1、短于1/2；覆盖2/28；350归范围；换值后Q1=325 | 实际分组用Q1，文字误称短于两晚；1红灯；350边界原绿灯 | `analytics/sleep_strength._reference/_summary`复用实际四分位数、逐夜比较数和覆盖，无新阈值 | “低于这两晚参考的下四分位数 350 分钟”“短于 1/2 晚”“参考覆盖 2/28 天”；0/1夜不编四分位数。`test_final_sparse_sleep_reference.py`；[旧红灯](../artifacts/final_repair_20261201/sleep-zip/before.xml) | 通过 |
| B2 历史仅日摘要 | RHR62 bpm、n4，无原样本／仅引用／确有样本 | 日值与保存计数不冒充4个原样本；各可查范围明确；旧字节不改 | 两种无样本摘要及实际页面3红灯，真实样本原绿灯 | `ui/review_page.frozen_body_point_details/body_point_records_label`及点选标题：按实际冻结样本／仅引用／摘要区分，不读当前DB补造 | 实际点选显示“本报告冻结日代表值”“62.0 bpm”“已保存计数 n=4；原样本未保存”。`test_final_report_reading_boundaries.py`；[实际手机历史点与原字节下载](../artifacts/final_repair_20261201/reading-browser/browser.json) | 通过 |
| B3 共同限制重复 | 三原组位、当周与多期均无睡眠；另加第2原组位缺RIR及11/17反例 | 共同限制普通正文一次；各窗口场次／配对数和原组仍独立；独有限制保留 | 4条共同限制每条重复6次；1真实红灯 | `period_report._sleep_strength_lines`按确切文字、方法／条件／来源／完整性作用域汇总，列出各适用窗口及原组位 | 共同限制各1次；本期1场、多期2场均配对0，6原组保留。独有RIR限制只列第2组位，原六场18原组及11/17反例仍在。`test_final_report_reading_boundaries.py`；[实际桌面页面／下载](../artifacts/final_repair_20261201/reading-browser/browser.json) | 通过 |
| B4 缺项补充方向 | 运动员RIR、体重／次数定义、商业许可、纯记录不足 | 按结构化方法／定义／许可／个人缺项说明；合法部分保留 | 原5项普通文字／页面红灯：错误建议补记录解决方法或许可缺口；独立复核再补2红灯：冗余受限／不适用定义污染实际缺方法的原因 | `knowledge/metric_retrieval.py`返回实际已审核绑定／用途类型缺项；`product.explain_metric`和`ui/health_explanation.py`按类型解释，只将仍未覆盖的具体证据用途归因到相应受限或不适用绑定；个人记录缺项独立 | 分别指出缺相应人群方法、测量定义审核、当前商业用途许可；仅个人记录不足才建议补记录。`test_missing_evidence_guidance.py`及[固定21题与四题缺项](../artifacts/final_repair_20261201/knowledge/) | 通过 |

## 数据与冻结边界

原分析快照只表示当次分析及选项，未记录逐晚确认、替换及撤回，不能代表历史每晚已确认。因此本轮增加最小逐夜确认关联，引用原不可变分析、声明、源记录版本和实际保存时间；不遍历浏览快照、不修改Apple原样本。每晚按报告截止前真实`saved_at`选择最新版本，同一时刻按序号，落库顺序不替代实际保存时间（自主换序红灯见`save-order-before.xml`）；撤回是独立tombstone，不回退较早来源。仅片段身份确认不升级整夜完整性，同源同版本同边界的原来源合格完整性仍保留。

普通正文、页面、观察详情及下载均消费该报告冻结值。原观测可见时间与用户保存时间分开；420分钟片段不混入24h450分钟总量。来源版本变化给出需重新确认的具体原因；已撤回则显示本次未沿用，不要求用户重新确认。轻量首屏只附确认状态、日期、时间和原因，不载入大声明或原修订对象。保存声明只改变报告专用输入版本，不重签原训练建议。

## 最短复测与最终验证

命令从不含私人`.local`、凭据或模型配置的独立checkout运行。可用公共库需另指向合法测试副本；以下核心反例使用合成输入，不需要用户PDF或真实健康库。

```bash
PYTHONPATH=src:. /path/to/apple/.venv/bin/python -m pytest -q \
 tests/integration/test_final_same_catalog_instances.py \
 tests/knowledge/test_final_sentence_bindings.py \
 tests/integration/test_final_bodyweight_report.py \
 tests/integration/test_final_sleep_zip.py \
 tests/science/test_final_sparse_sleep_reference.py \
 tests/integration/test_final_report_reading_boundaries.py \
 tests/knowledge/test_missing_evidence_guidance.py
node --test tests/training/strength_picker_events_check.cjs tests/training/strength_calendar_keys_check.cjs
/path/to/apple/.venv/bin/ruff check src app.py tests tools
```

真实入口工具沿用同一组参数：`--output /path/to/new-receipts --temp-root /path/to/synthetic-workspaces --browser-executable /path/to/chromium`，分别运行`tools.final_instances_bodyweight_browser`、`tools.final_sleep_zip_browser`、`tools.final_report_boundaries_browser`、`tools.final_sentence_browser`。均用正常训练／保存／后台报告／点选／下载逻辑；可固定外部时钟，不替换业务结果。

本机Chromium1248及已有共享库的路径、模块实际导入和默认知识副本见[隔离回执](../artifacts/final_repair_20261201/isolation.json)。整仓源码、逐项收集归属与JUnit最终结果已在[唯一验证目录](../artifacts/final_repair_20261201/validation/)记录，不把专项数量累加为整仓数量。

## 教材与知识覆盖

当前公共库有三份教材：*The Physiology of Exercise*第3版（281页）、*Open Textbook of Exercise Physiology*v1.0（778页，部分章节未完成）、*Anatomy & Physiology 2e*的OSU/Biga等2025改编版（2070页，并非OpenStax2022原版）。前两者CC BY-NC4.0，第三者CC BY-SA4.0；组件许可仍分别核对。实际已审核的教材用途包括VO₂定义／测试协议，另两本目前属于背景资料，不能据文件页数认定主题完整或用于个人处方。[精确版本、许可及已审核用途](../artifacts/final_repair_20261201/knowledge/textbook-inventory.json)来自合法公共库，只读核对，未使用用户PDF内容。

固定21题沿用Gold-2、原合法冻结语料、K=6、原评分器和零外部模型；正式前后回放已逐题保持原10/14完整来源合同、7/7应拒答或跳过及数值越权0。专业Gold、人体因果／处方效度与新外部授权不计入本轮工程完成条件。


## 保留行为的实际回归入口

| 既有行为 | 本轮回归证据 |
| --- | --- |
| 原六场6夜、两组各3场、中位数9/10、差−1、11/17反例；逐原组与旧字节 | `test_repair_sleep_strength_report.py`和`test_sleep_strength_completeness.py`；[正常后台周/月及实际下载](../artifacts/final_repair_20261201/original-delivery/results.json)两期均通过；后续更正999不替换原10。原Goal独立六场、flat三周及月RHR70/4天由既有测试保留。 |
| 96h真实训练间隔与168h睡眠配对间隔；17:55已签发、17:58到达、18:01新建议 | `test_current_training_session_phase.py`、`test_repair_sleep_strength_report.py`及current-training系列；[真实训练时态回执](../artifacts/final_repair_20261201/sleep-training-delivery/receipt.json)已通过，旧建议保留，B不混A实做。 |
| 普通报告力量17条／身体17条；缺周；首屏轻量；更正后冻结原值 | [桌面周／手机月实际菜单与图点](../artifacts/final_repair_20261201/catalog-delivery/results.json)两期通过；两类各排序第17条；周力量线`[10,null,10]`且只有两有效标记；身体原样本67 bpm；默认与刷新只读轻量reading-view，未读大型完整对象。新／旧完整／旧部分内联由`test_report_full_catalog.py`、`test_legacy_lazy_report.py`、`test_legacy_summary_calendar.py`保留。 |
| 单边30 kg三原组一表、普通下载无内部hash、旧字节、权限、异步重试、部分周期 | `test_report_prose_20261201.py`、`test_repair_report_review.py`、`test_followup_report_evidence.py`及队列／冻结系列；实际普通下载见原六场、F2、F3、F4和轨迹回执；来源撤回／用途变化仍保留合法定位及历史正文，受限原文沿用既有读权检查。 |

所有最终浏览器的源码身份已逐项对照当前交付文件，[浏览器身份汇总](../artifacts/final_repair_20261201/validation/browser-verification.json)为`all_match=true`。新F2实际入口的正式通过回执为[同源与仅A分歧的四份后台周/月](../artifacts/final_repair_20261201/knowledge/sentence-browser-preflight2/receipt.json)：包含逐句命题／关系／限定条件／来源／第4页定位，以及实际下载与签发字节一致。前缀preflight2是工具运行目录名，该轮为固定产品源码上的完整通过，不以之前失败的工具期待作为产品通过。

## 首轮整仓断言更新说明

首轮完整收集并执行2,903项，2,898通过、5处旧合同断言失败，原始日志/JUnit和未改源码身份保留在[validation-initial](../artifacts/final_repair_20261201/validation-initial/)。均为本轮明确改变的返回／展示合同：

- `test_followup_report_evidence.py`三个参数用例原要求冻结context精确等于调用者context，排除了本轮必须冻结的合法派生`metric_evidence`。新断言仍逐项核对调用者context、不假定人群，并正向核对版本与实际派生条件；原冲突、verified、scope_unverified判断全部保留。
- `test_repair_report_review.py`原要求报告与通用建议时钟完全相同。本轮逐夜确认只影响报告专用时钟，新断言分别核对通用时钟不变和报告专用完整版本（含初始0）。
- 同文件另一用例要求旧“人工声明”字面措辞。300分钟人工片段、A期450分钟及B期420分钟的原数值/来源、声明原样与旧冻结读取断言全部保留；新断言改核对新普通口径句，并正向核对人工声明origin。

这两文件相关34项已通过，未改任何产品代码或既有预期数字；随后重新运行整仓，使最终收集、每个JUnit用例和交付测试文件对应。未通过的首轮不计入最终通过数，不删失败回执。


## 最终源码与结项证据

最终Python整仓 **2,903 passed / 0 failed / 0 skipped**。四片为609、739、746、809项，每个收集node恰好执行一次，无遗漏、额外或重复；逐项与JUnit核对结果见[verification.json](../artifacts/final_repair_20261201/validation/verification.json)及[收集与分片清单](../artifacts/final_repair_20261201/validation/collection-manifest.json)。627个产品／测试／工具／配置文件运行前后逐项相等，源码清单摘要为`0e9708cacba36e1e873995c6c2a300c656053fb0b24ee6ef9f08f272b0ea48af`，原始文件清单见同目录`source-before.json`及`source-after.json`。实际导入源码解析回交付仓库，默认健康数据库不存在，默认知识路径只落合法测试副本。

Ruff、源码/测试/工具/文档的空白检查、JS语法和两份JS检查文件 **7 passed**，回执在`validation/`。一次既有`record_property`与JUnit xunit2格式兼容警告保留在原日志，不跳过任何用例。原始终端、XML、冻结Markdown保留原字节，不为清空差异而重写。五份用户PDF及两份Goal文件的哈希均未变，见[保护文件回执](../artifacts/final_repair_20261201/protected-files.json)，均不纳入提交或测试材料。

F1/F3最终真实入口为[实例及徒手周月回执](../artifacts/final_repair_20261201/instances-bodyweight/browser-final/browser.json)，F4为[标准ZIP实际上传后周/月](../artifacts/final_repair_20261201/sleep-zip/browser-delivery/receipt.json)，F2为[同来源多命题、仅A分歧的四份报告](../artifacts/final_repair_20261201/knowledge/sentence-browser-preflight2/receipt.json)，B2/B3为[历史点选与共同限制](../artifacts/final_repair_20261201/reading-browser/browser.json)。每组均实际操作后台/菜单/图点或观察/下载；实际下载等于各自冻结正文，源码身份与交付相等。截图仅补充，判断同时依赖原始输入、实际签发payload、选中身份、页面值及下载字节。

## 固定21题与剩余材料

正式对照为[修前回放](../artifacts/final_repair_20261201/knowledge/replay-before/evaluation.json)和[修后回放](../artifacts/final_repair_20261201/knowledge/replay-final/evaluation.json)，均Gold-2、相同合法冻结语料及索引/绑定身份、all候选范围、K=6、同一评分器、零外部模型。两侧`PYTHONHASHSEED=0`，仅控制既有set遍历在同分组的顺序；未改排名或评分代码，未将试跑随机排序差异算提升，说明见[回放执行环境](../artifacts/final_repair_20261201/knowledge/replay-execution.json)。两侧源码运行前后均相等；[逐题严格对照](../artifacts/final_repair_20261201/knowledge/fixed-condition-comparison.json)确认21题状态、权限、排名和评分均一致，只有本轮要求修正的用户解释变化。

| 指标 | 修前 | 修后 | 分母 |
| --- | ---: | ---: | --- |
| Recall@6 | 87.5439% | 87.5439% | 19题 |
| Precision@6 | 37.3016% | 37.3016% | 21题 |
| 必需子主张覆盖 | 83.8235% | 83.8235% | 17题 |
| 最低／完整来源合同 | 10/14 | 10/14 | 原14个预期可答题 |
| 应拒答或跳过正确 | 7/7 | 7/7 | 原7题 |
| 数值越权 | 0 | 0 | 原21题实际权限 |

四题未覆盖完整合同的实际普通页逐句对应结构化`evidence_gaps`及basis，见[四题用户文字](../artifacts/final_repair_20261201/knowledge/four-gap-user-guidance.json)：体重与同负荷次数缺相应测量定义审核；运动员RIR缺相应人群适用的已审核方法；商业设备能量解释受当前用途许可约束。获准可答部分保留，个人记录缺项另列。冗余受限或不适用定义不再污染其他实际缺方法的原因，独立正反回执在`instances-bodyweight/cross-review-guidance-{before,after}.json`。

专业答案Gold分母仍为0，10/14衡量固定来源合同而非自然语言准确率。未新增独立专业审核、真实人体效度、个体因果或处方效果的验证；未获许可的新材料不加入本轮语料。这些研究与材料边界单列，不改变八项软件验收全部通过的结论。[公开材料检查](../artifacts/final_repair_20261201/knowledge/public-material-check.json)确认未发布原文、数据库/导出文件或凭据；正式知识回执见同目录README。
