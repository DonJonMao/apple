# 从周月报跟进到下一次练前 · 4.28

## 一组实绩有四种用途

| 问题 | 数据与边界 | 入口与回归 |
|---|---|---|
| 记录写了什么 | 原组身份、修订、实际值、量纲始终可以查。两端能唯一顺序定位、相邻、组位与负荷口径等身份一致时才显示算术差。缺开始时刻仍能读已知结束时间和原值。换条件保持原值，分开读 | workflows/observation_execution.py 的 recorded_delta 和 record_delta，test_record_delta_428 |
| 可以进入哪项统计 | 本期实际覆盖、同期各自纳入中位数的场次、多期参考任务使用各自窗口与原分母。两端各自有中位数不保证能做差。当前未结束的周与月按资料截止截取 | workflows/weekly_reading.py、multi_period.py、report_catalog.py，test_report_endpoints_425 |
| 支持什么表现判断 | 按现有工作组有效性、是否同一动作任务与场内实例、器械、负荷和口径、侧别、动作协议、位置、顺序及执行信息判断。多场同日不依赖查询顺序。保留实际休息、计划、间隔推算和自报余力各自语义。缺值不作证据 | workflows/report_graph.py、report_synthesis.py 复用事实序列和合格转移，test_monthly_428、test_report_graph_interface_428 |
| 能更新哪个旧问题 | 按签发来源、目标、组位、条件和原组引用重查当前修订。历史补录、原组订正、新场次、不可沿用的新条件分开。旧问题前值及当前两端分开引用 | workflows/observation_followup.py、observation_handoff.py，test_progress_428、test_followup_427 |

实际休息等条件是否足以更新一个具体观察由已有资格规则决定。单独的差值不授权进阶、调重量或改计划。不同日期训练同一部位时，某一项的新实绩不能转移到另一个动作。报告统计窗口、资料截止、签发、实际发生、首次可见、修订事件和练前开场及读取时间各自保留。开场后才签发的结论不回填当前练前。测试见 test_observation_publication_visibility。

## 原因与变化

- analytics/report_observations.py 为短序列的连续变化补日期。workflows/report_synthesis.py 先看各动作的完整组位向量。首末场相同仍检查中间峰谷。缺组、改变计划、器械或组序只限定对应动作的可用区间。其他动作不需要同时具有同种形态。同任务只有单场时，仅在原组能一一对应情况下合并正文，保留逐组事实。
- workflows/observation_prose.py 传递器械消歧并区分记录与严格判断。report_reading.py 把标题、练前身体配对、动作焦点、原始引用和下载正文绑定。将逐组限制和原签发归入查证层。新签发显示原件时刻的秒数。workflows/period_report.py、multi_period.py、report_objects.py、report_catalog.py 和 ui/report_observations.py 分别处理签发、事实窗口、阅读对象版本及兼容路径。保持既有序列身份，不重建旧件。
- training/session_review.py 与 session_review_reading.py 升级练前签发与阅读投影。分别展示当前可记录组、计划、最近实绩和后组观察。当前计划、草稿和安全限制仍优先。ui/strength_component/workbench.js 与 workbench.css 分离记录按钮与只读查证，保留键盘返回、原组修订和旧版展示。由 test_pretraining_followup_428 和 25 项导航实测保护。
- ui/report_graph.py、report_graph.js、assets/report_graph.css 按签发内引用和修订定位。标题打开对应起止组、连续转折或组位向量，身体解释指向相关日期和反例，最新复查与最初关注分两个入口。优先显示实绩，标明结束时间，ID 和修订在下层。文字、数值和形状共同表达状态。
- 新签发使用 joint-period-report-4.28.0、calendar-multi-period-1.11、observation-reading-13、report-reading-view-15、working-set-graph-6、session-pretraining-review-1.14.0 和 pretraining-reading-10。历史重开使用原件哈希回归。测试启动器仅在原进程的本机端口做就绪探测。

## 科学边界

[方法说明](master_science.md)关于本人基线、同来源协议、不同夜、可见性和训练前配对的章节，以及 [RIR 资料](v15_rir_preprint_evidence.md)仅支持保守解释。余力变化是本人对剩余次数的估计，不是最大力量或肌肉形态测量。睡眠反例削弱单一时长解释，不能证明恢复。组间分布、训练量和已记录组数没有转换成刺激量、肌肉增减或伤病预测。没有新增阈值、评分或处方。个体效应、方法有效性与因果判断仍待专业复核。

[正式回执、复现和限制](../artifacts/decision_428/README.md)
