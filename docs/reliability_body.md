# 身体对照的代码责任表与合成验收

## 基线复现

在 `4cfb698e` 独立检出运行跨入口包的 `run_probes.py`。下列路径相对于当次输出。训练由训练服务写入，身体由合成导入和独立的来源到达时间生成，未接触个人资料。

| 编号 | 事实来源与资格 | 计算、消费与失效 | 首次偏差和实测结果 |
|---|---|---|---|
| B01 | 原组 UUID 与修订组成有向边。两端必须同条件、同工作位、前后相邻，练前身体修订要与自身来源、协议一致。睡眠和静息心率各有独立来源 | `analytics/report_observations._paired_changes → body_observations` 形成严格对。 `observation_prose._body_priority` 选择方向，`month_body_review._pulse` 撰写月报。周报、多期、行动读取各自窗口。训练事件、身体可见修订、窗口、时区、签发算法变动时重算 | `body/heartrates/{disjoint,disjoint_up,same_first_up}/month.md`。11/03→07 的睡眠和 11/11→15 的心率没有共同对照，按最后一段回落选心率，先称不一致，再称也伴随。首对加 62→68 后仍让末对 63→61 改写结论 |
| B02 | 每个严格对包含两组与两边身体修订，按组位、场间和醒来日分别去重；执行条件需相同实例对和有效测量方法 | `month_body_review.body_highlight → report_reading._monthly_links → month_body_facts.bind_pairs → monthly_facts._Document`。签发、重开、详情、下载、图表共用冻结件。新签发按版本隔离，旧件不补造新关系 | `body/first/walk.json` 和 `logs/walk_first.out`。摘要数来自全量，`_selected_pairs` 裁剪入口和条件，8 份单动作只可达 15/24 对，7 份缺 9 对。仅末晚改向从 3/3 变为 1/3。双动作另验。图表还会自行加入有身体记录的原组 |
| B03 | `source_revision` 中同一来源、设备、协议的睡眠区间。事件发生与修订可见时刻分别受训练开始、报告截止约束。睡眠扣除清醒并取并集 | `analytics/sleep_strength._build_sleep_strength` 按训练开始和协议缓存前 24 小时。周月、多期经 `period_report._sleep_strength_lines` 写原文，`ui/review_page` 读冻结表。算法和签发版本参与新请求 | `body/nap/{early,after,cutoff,none}/audit.json`。主睡眠 420 分钟。午睡 14:35 和 20:35 到达均显示「练前已可见」和总量 450。可见性只属于选中片段，缺少总量自己的截止。无午睡和截止后到达均为 420 |

失配的修订或断裂端点须在签发前拒绝。合法的单项测量、缺口、反例和事后可见记录各自保留。不可把晚到资料用于练前判断，也不能把不同训练的测量合成一条解释。
