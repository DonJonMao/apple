# HealthZIP 4.30.0 本地验收记录

2026-12-18，上海时间。仓库 DonJonMao/apple，分支 `feat/healthzip-monthly-v3`。仅隔离的合成数据。没有推送、合并、部署、在线模型调用、真实健康数据访问或依赖升级。

| 阶段 | 本地提交 |
| --- | --- |
| 开始与问题基线，4.29.2 | `fe33f0a8c81ddcf8379ffe26e9cffe8936caf3ed` |
| 先入库的反例与最小正对照 | `e4a7614ccfdeb6bc8ccf9feac832da0138d345c3` |
| 实现、复测工具与回归 | `5dec3d3c4f99de9c0766eeb909f7a0d10b17c540` |

交付文档提交号见本地合成验收包的 `VERSION.txt`。本轮按下列合成输入和入口核对通过。全仓 Ruff 仍失败。大月冷签发变慢，真实用户理解速度与真实设备表现待验证。

## 1. 问题复现与归属

原包 SHA-256 为 `bacdd1d33abc964c740119c210b74e8854b58d306d93d15a3da0bc809bd09b7f`。解压后按原清单校验。先用附件基线核对，`--expect-fe33` 退出 0，普通检查因已知错链退出 1。再将该提交代码独立展开并重新生成六批月报，原始 AppTest 的 56 份中 46 份命中 58 个入口，44 正确、8 混入、6 全错。另 10 份未命中，未作通过处理。6 对仅多一组卧推的输入均复现错链切换。入库最小回归首次运行 5 失败、1 通过，包含不同动作、日期与总数，详见 `evidence/red.log`。

以 `matrix/down_first_e1r1b0` 为 A，`matrix/down_first_e1r1b1` 为 B。11 月 3、10、17、24 日先做 3 组下拉再做 4 组划船。B 只在 26 日另练 60 kg 卧推 8 次。两份旧文的划船部分相同。

**A 的旧签发发现原文**

> 高位下拉第 3 组连续 2 次回落，10→8 次。动作分化，第 1、2 组持平。坐姿绳索划船 第 5 档，每场实记 32 次。前 3 组记录合计 24→26 次，首组 8→11 次，第 3 组 8→7 次，末组 8→6 次（最近两场持平）。各组自报余力减少 3→0 次。第 2、3、4 组实休 180→360 秒。坐姿绳索划船（第 5 档，11/03 至 11/24）4 场每场均为 32 次。前 3 组合计 24→26 次，首组 8→11 次，第 3 组 8→7 次，末组 8→6 次（最近两场持平）。各组自报余力减少 3→0 次。第 2、3、4 组实休 180→360 秒。

**A 的新签发发现原文**

> 高位下拉第 3 组连续 2 次回落，10→8 次（最近 10→9→8）。动作分化，第 1、2 组持平（10 次）。坐姿绳索划船 第 5 档，每场实记 32 次。前 3 组记录合计 24→26 次，首组 8→11 次，第 3 组 8→7 次，末组 8→6 次（最近两场持平）。各组自报余力减少 3→0 次。第 2、3、4 组实休 180→360 秒。

B 的新版在此后增加“胸大肌｜11/26 杠铃平板卧推 仅 1 场，合计外重60 kg，8 次。”A 的发现段由 289 字变为 174 字，B 由 322 字变为 211 字。两者对每场 32 次的陈述均从两处合并为一处。

| 输入及入口 | 全身组 | 应有划船 | 实有划船 | 混入下拉 | 漏划船 | 页面全部原组选项 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| A 旧第一条 | 28 | 16 | 16 | 0 | 0 | 四日各 1–4 组，共 16 |
| A 旧第二条 | 28 | 16 | 16 | 12 | 0 | 上述 16 加四日下拉各 1–3 组，共 28 |
| B 旧第一条 | 29 | 16 | 16 | 0 | 0 | 四日各 1–4 组，共 16 |
| B 旧第二条 | 29 | 16 | 0 | 4 | 16 | 仅四日下拉第 3 组 |
| A 新版 | 28 | 16 | 16 | 0 | 0 | 四日各 1–4 组，共 16 |
| B 新版 | 29 | 16 | 16 | 0 | 0 | 四日各 1–4 组，共 16 |

新版默认均为 11/03 18:14 第 1 组，修订 2，A 的组 ID 为 `62f81ed2-2e13-5037-b5cc-ba9201cba3d5`，B 为 `b766fb50-6561-51fc-86af-3c771e3a7b05`。第 5 档的四场向量为 8/8/8/8、9/8/8/7、10/8/8/6、11/8/7/6。末组轨迹仅四个末组，余力覆盖 16 组，实休覆盖 12 组。下拉第 6 档的近期回落仅 11/10、17、24 的第 3 组，10→9→8。11/03 的第 3 组保留在整月轨迹和下次核对中。全量原组 ID、修订、日期、实例、误入、遗漏、链接和选项见 `evidence/contrasts.json`，按版本分别列出。不同库按物理字段核对，同库按 ID 和修订核对。

## 2. 改动与可回退边界

- 过去分布说明先变成文字，再继承分区全体或某个重点的序列。局部有重点时，还可能把整个分区标成已讲完。现在 `recorded_progress` 与 `report_synthesis` 保留实例、执行条件和片段成员，`work_inventory` 与 `report_highlights` 按真实覆盖范围组装。动作改名、改标点、内容包含或插入无关动作均不参与证据选择。动作自身换序、换器械或受限仍按原有资格切段。
- `monthly_facts` 将来源身份、组位、角色、资格、向量及有序引用写入 `monthly-facts-1` 的事实表、目录与有序版面。原文和界面读同一冻结内容。普通连接词不造链接。“本卡全部记录”标明并集，组位、场次、近期片段、余力和实休分别定位。去掉新版从成文查找句子或通过序号恢复证据的路径。旧格式及非文档路径保留 `_historical_links`，历史链接保留原意。
- `month_body_facts` 核对可见的来源与修订、方向、负荷、两端和反例。事件、比较中断和当前提示分开。练前与录入区分上次实记和最近可比，快捷记录不凭表单顺序推定实际先后。核对冲突时再次验证被确认的修订。
- `report_integrity` 与 `period_report` 在写锁外准备和校验，提交时复核输入、缓存、签名与子件，保留原有事务和幂等请求。失败时回滚，界面可查看此前有效签发和重试。轻量预览引用已冻结图表。签发改为 `joint-period-report-4.30.0`，图表 10、观察 17、阅读 19、多周期 1.15、目录 3，集中由 `report_versions` 区分旧格式和可用能力。报告 ID 在展现时参与路由绑定，未识别的文档或错误角色不回退到最新报告。
- 不新增评分、自动加重、健康诊断、第二套推断或远程服务。未指定部位的动作仍单列。只读查看不写入本次训练。

## 3. 实际签发原文与正反对照

### 全身四分化

`final/40/split/month.md` 节选

> 16 天 · 16 场、10 个动作、132 组
>
> 11/05 至 11/26 杠铃后蹲 合计外重90 kg，3 组各 6→9 次。11/05 至 11/26 杠铃罗马尼亚硬拉 合计外重85 kg，3 组各 9→6 次。11/05 至 11/26 俯卧腿弯举 第 6 档，3×12 次持平。各组自报余力均为 2 次。

罗马尼亚硬拉按 4 场 12 组展示，单个组位各 9、8、7、6 次。后蹲、硬拉和腿弯举都可独立定位，没有按部位行相加。卧推的总数与组间分布、肩部与辅助动作仍可查。

### 首项换重，后续两项换序

`final/48/same_switch_load/month.md` 节选

> 杠铃平板卧推 4×8，60→67.5 kg。4 场均完成 4×8。合计外重67.5 kg 在所列场次中仅 1 场。记录重量增加 7.5 kg。跨负荷不判同重升降。各组自报余力减少 3→0 次。第 2、3、4 组实休 180→360 秒。

辅助项依其新旧位置分段。固定 4×8 时，动作行区分自报余力一直为 2、0→3、3→0 和仅第 2–4 组延长休息。`steady_fly1` 仍在发现中给仅一场的夹胸提示一次，固定余力见卧推动作行。`pair_b`、`split_b`、`split_cost_b` 均从原表另查卧推 16 组、下拉近期 3 个末组，核对有序引用。字数只用于阅读对照。

| 情景 | 发现段字符数，旧 → 新 | “跨场记录不足”，旧 → 新 |
| --- | ---: | ---: |
| 45/minimal/pair_b | 143 → 164 | 0 → 0 |
| 45/minimal/split_b | 426 → 495 | 0 → 0 |
| 45/minimal/split_cost_b | 450 → 519 | 0 → 0 |
| 48/same_none_load | 205 → 218 | 0 → 0 |
| 48/same_switch_load | 1189 → 330 | 16 → 0 |
| 48/same_switch_load_plus | 658 → 362 | 0 → 0 |
| 48/steady_down_fly1 | 150 → 82 | 1 → 0 |
| 48/steady_fly1 | 150 → 150 | 1 → 1 |
| 48/steady_rest_fly1 | 150 → 102 | 1 → 0 |
| 48/steady_up_fly1 | 150 → 82 | 1 → 0 |

### 唯一受限与身体反例

`28/restriction_middle` 唯一不适为 11/10 第 3 组，保留 11/03→10 和 10→17 两条比较中断。11/17 正常 24 次，未在当天新增事件。历史待确认与当日限制仍分开。

`final/18/last_rebound/month.md` 的正反例同段展示

> 杠铃平板卧推 合计外重60 kg 第 1 组，4 场、4 晚。3 次相邻睡眠对照中，睡眠缩短与次数下降有 2 次共同出现，1 次反例（睡眠缩短但次数增加）。最近 11/17→11/24 睡眠缩短（420→390 分钟），次数反而回升（8→10 次）。不能确定原因，也不能判断整体恢复。

`final/48/pair_up_down/month.md` 与 `final/48/pair_down_up/month.md` 分别写明

> 11/17→11/24，杠铃平板卧推 合计外重62.5 kg 第 1 组，2 场、2 晚。1 次相邻睡眠对照中，1 次反例（睡眠延长但次数下降）。睡眠 7 小时→7 小时 30 分钟（420→450 分钟），9→8 次。只对上这两次。不能确定原因，也不能判断整体恢复。
>
> 11/03→11/10，杠铃平板卧推 合计外重60 kg 第 1 组，2 场、2 晚。1 次相邻睡眠对照中，1 次反例（睡眠延长但次数下降）。睡眠 7 小时→7 小时 30 分钟（420→450 分钟），11→10 次。只对上这两次。不能确定原因，也不能判断整体恢复。

`shorter_rest` 明示第 2、3 组实休 180→150→120→90 秒，不能把同步变化单独归给睡眠。52 份有身体来源的回放合计 1,705 组、304 场、282 晚、196 次场间对照。共享夜数按报告去重。按组位另有 1,093 个睡眠对，其中同降 97、反例 191、其他描述 805。静息心率 57 对中 4 同变、9 反例、44 描述。HRV 90 对仅描述。4 晚睡眠和 2 条心率晚到只可回看，另有 4 晚截止后隔离。独立校验详见 `evidence/body-final-audit.json`。

## 4. 检查范围、失败与恢复

| 批次 | 回放数 | 本期工作组 |
| --- | ---: | ---: |
| 原训练 | 40 | 1,093 |
| 原身体 | 18 | 264 |
| 追加 | 28 | 1,007 |
| 组合 | 45 | 2,814 |
| 探索 | 48 | 1,478 |
| 本轮矩阵 | 56 | 1,500 |
| 每个版本合计 | 235 | 8,156 |

批次有重复。所有 235 例在各自独立临时库生成，按 SQL 工作组、原始输入和不同版本物理字段核对。新版 235 份均命中，最终 0 失败、0 正常样本误拦。`leg_plus_one` 37/37、`split` 132/132、`split_all_free` 132/132、`row_cost_split` 136/136。`evidence/summary.csv` 含每份新旧发现、身体段、字数、重复次数、下载正文摘要值。

新版检查了 1,050 条兼容判断的引用映射。冻结事实分类为 attempt 3、body_pair 1240、break 982、card 340、check 235、collection 281、companion 46、coverage 6、decline 175、delta 1580、event 14、notice 3、observation 98、order 5、pair_summary 45、peak 6、rest_seconds 87、rir 615、series 4323、slot 2069、task 650、visit 2507。这些计数包含共享来源与背景事实。全部检查原组存在、去重和目录覆盖，另按类别检查向量、组位、实休、余力、身体来源等。关键情景再核对自然语言、链接及实际选项。没有逐字人工审核每个句子。

### 实际页面与选择器

Streamlit AppTest 在矩阵全部 56 份上按实际 href 导航、核对默认项并逐个切换，包含旧探针未命中的 10 份。对照原始表核实报告、实例、日期时刻、组位、值、单位、RIR、实休、ID 及修订。

| 目标 | 入口 | 逐项选择 | 未命中或失败 |
| --- | ---: | ---: | ---: |
| 划船分布 | 56 | 896 | 0 |
| 下拉持平或增加 | 32 | 384 | 0 |
| 下拉近期回落 | 16 | 48 | 0 |
| 下拉其余组位 | 16 | 128 | 0 |
| 额外卧推 | 28 | 28 | 0 |
| 下次核对 | 56 | 256 | 0 |
| 合计 | 204 | 1,740 | 0 |

AppTest 逐案回执在 `evidence/entry/release-links/`。选项可跨入口重复。浏览器另以 Playwright 驱动真实 Chromium 159.0.8154.6，1440 CSS px 用键盘，390、320 CSS px 用触控仿真。

- 训练月报 A、B、四分化、辅助换序、余力增加加夹胸、月中受限共 6×3 个视图，入口按情景核对。概览点一次见依据，再一次可查首条修订。展开目录再点动作共两次。打开签发原文再点对应句共两次到默认组，换组另需打开选择器和点选。A/B 的划船各选遍 16 组，另验同分区下拉、组位、场次、实休和余力。B 错误角色、跨报告绑定和旧下标均拒绝。18 次下载逐字节比对签发原文。弹窗关闭返回、滚动、横溢、根字号 24px 与 CDP 2 倍视觉缩放分别核验。
- 身体页 `different_actions`、`last_rebound`、`pair_up_down`、`pair_down_up` ，新版 12 视图、18 个图表入口、30 条链接、162 次端点访问，旧签发 12 视图、18 个图表入口、12 条链接、66 次端点访问。实测能从反例核对两天、负荷与实绩，合计 24 份下载与各自冻结正文一致。
- 训练录入另测两种输入和三种宽度。上次实记 11/26 乙杠铃 7 次与最近可比 11/20 甲杠铃 10 次分开，来源相同时合并。修前历史返回偏移 1,625 和 2,137 像素，修后 6/6 恢复原焦点，偏移 0。记录主按钮最小实测 118×44 和 270×48，核查的记录页目标至少 24×24。非法 9.5 次草稿保留，回执丢失重试一次落库。390 宽度实测第三页抢先提交相同值，重新进入复核，选择保留已存值后不新增修订。
- 旧库由 4.29.2 真正签发后用 4.30.0 只读打开 235/235，重签 0。原文、签名、目录、审计和库散列保持。390 和 1440 宽度下 A 两个历史入口仍为 16、28，B 仍为 16、4，旧下载分别为 42,308 与 46,346 字节。旧签发有已知归属错误，解释历史时需标明版本。新逻辑只适用于重新签发。两种宽度另测写入失败、查看上次有效件、重试、下载与刷新，训练账本不变。
- 浏览器截图和逐步回执见 `evidence/browser/`、`body/`、`entry/mobile-final/`、`entry/mobile-last/` 与 `storage/`（均在 `evidence/` 下）。只对上述选定输入执行真实浏览器。其余报告保留结构与离线复查结果。

### 组合与操作序列

额外 115 例签发与重开全部成功，合计核对 2,630 组，未绘制 0。高风险 2×2×4×2×3 穷举 96 例，覆盖回落、等总数再分配、执行四态、多部位、局部缺失。留出样本用器械坐姿推胸、上斜史密斯卧推和杠铃俯身划船，13/13/13 改成 15/13/11 时总数仍为 39，另一动作末组 14/14/13/12 只取后 3 点作连续回落。一般维度覆盖计划、自由与快捷、动作数和同名实例、目标归属、顺序、缺组、器械、最大值并列、跨日跨月与来源可见性。4,320 有效候选选 19 行覆盖全部 272 个可行二因子值对。单项、两项或两个同名实例均无首项后的两个辅助动作可互换，排除这 3 个值对。逐项覆盖见 `evidence/entry/release-grid/coverage.json`。

`test_recording_sequence.py` 种子 235、1638、4292。逐步对账可选开始、保存、回执丢失与重试、同 ID 异值、编辑撤销、双页旧修订、跨日与结束、签发并发编辑、补入、缓存、旧件重开、再签发和下载。另测真实冲突、第三页抢写、刷新和返回焦点。

### 故障注入和修复过程中发现的问题

下表均在有效对照正常的前提下检查指定失败原因或实际阻止写入的结果。测试均位于 `tests/integration/`。

| 故障或最小变化 | 拦截位置和测试 |
| --- | --- |
| 16 组中换 1 组、16 扩成 28、漏一组再重复、向量错值、实例错配 | `test_monthly_fact_contract.py::test_document_rejects_corruption_before_sealing` 检查 claim_range、task_members、vector、instance |
| 错修订、错一周、档位作 kg、RIR 0 变缺失、首组填入计划休息、3 点扩为 4 点 | 同一测试核原始身份、时间、单位、source_rir、source_rest_seconds、decline_range |
| 重复链接、越截止、清空发现、漏工作组、覆盖造假、删比较边、错全序列或短片段、空目录、冻结后修改 | 同一测试共 20 处签发前注入，另验冻结摘要。全序列污染先命中 body_observation_membership，另保留直接 series_source 和片段独立断言 |
| 身体双端互换、来源修订、可见时间、反例清零、修改分钟数 | `test_monthly_body_integrity.py::test_corrupt_body_observation_prevents_issue_and_retry_preserves_work` 六种注入，报告 0、原组 12，重试恰好 1 份。另测重复、错目标、负下标与重复索引 |
| 同文不同来源、包含关系、换序、特殊字符、错报告、错角色、旧下标或未来版本 | `test_frozen_routes_do_not_depend_on_sentence_matching_or_ordinal` 与 Chromium 拒绝路径 |
| 缓存或子件字节、签名、跨库身份、热缓存命中后编辑或取消、写入中断、坏回执 | `test_report_publication_integrity.py` 验证拒绝、事务回滚、跳过坏件、可恢复重试与原件不变 |
| 同 ID 不同内容、冲突确认后第三次写入、写组异常、无开始时间 | `test_recording_reliability.py` 验证保留冲突、单次写入、回滚和不虚构前序完成量 |

中间轮遇到的正常输入误拦包括将分配变化误限为总数恒定、跨月待核参照、合法 bpm 别名，以及把描述边当成严格比较边。修正各自范围后重放。另纠正受限情景下核对入口 4 组与实际 2 组的不一致。长轨迹首末相同也保留中途反转。组合检查初版两例同场同名歧义被预期成严格配对，独立查旧版和原始实例后改为同时断言歧义限制及异名可配的正对照。浏览器离屏记录首次读取为空时，滚动到目标并等真实可见文本，再核日期、次数与修订。中间全量测试发现全序列污染先被身体索引校验抓住，已补单独片段注入验证下一层。最终结果不计入中间失败轮次。

## 5. 性能与未验证范围

同机独立 SQLite 备份，秒。每格为中位数 / 尾部。冷签发清分析缓存，3 次取最大值作尾部。热缓存与重开各 24 次取 P95。Chromium 1440×940 新上下文各 5 次，首屏、展开与下载取最大值。原值、环境、首个点击目标、分阶段复测见 `evidence/storage/performance-release.json`。

| 组数 | 操作 | 4.29.2 | 4.30.0 |
| ---: | --- | ---: | ---: |
| 132 | 冷签发 | 1.356 / 1.996 | 1.498 / 2.125 |
| 132 | 热缓存 | 0.019 / 0.047 | 0.021 / 0.041 |
| 132 | 重开 | 0.015 / 0.041 | 0.016 / 0.018 |
| 132 | 首屏 | 2.461 / 3.413 | 3.232 / 3.479 |
| 132 | 展开依据 | 0.091 / 0.094 | 0.102 / 0.107 |
| 132 | 下载 | 0.112 / 0.125 | 0.116 / 0.122 |
| 136 | 冷签发 | 1.471 / 1.475 | 1.675 / 1.783 |
| 136 | 热缓存 | 0.023 / 0.051 | 0.025 / 0.051 |
| 136 | 重开 | 0.019 / 0.043 | 0.021 / 0.029 |
| 136 | 首屏 | 2.322 / 3.829 | 1.100 / 2.442 |
| 136 | 展开依据 | 0.089 / 0.090 | 0.085 / 0.090 |
| 136 | 下载 | 0.078 / 0.086 | 0.110 / 0.116 |
| 966 | 冷签发 | 24.434 / 25.244 | 27.688 / 28.145 |
| 966 | 热缓存 | 0.395 / 0.499 | 0.362 / 0.522 |
| 966 | 重开 | 0.421 / 0.501 | 0.362 / 0.495 |
| 966 | 首屏 | 3.042 / 3.226 | 3.014 / 3.191 |
| 966 | 展开依据 | 0.668 / 0.672 | 0.681 / 0.722 |
| 966 | 下载 | 0.320 / 0.358 | 0.273 / 0.281 |

冷签发增加了事实构造与校验，966 组中位数增加约 3.25 秒。展开 918 条依据的中间版本为 1.196 秒，压缩长序列的重复表达后为 0.681 秒。第 918 条可展开并核对修订 2，返回焦点正常。132 组首屏中位数增加 0.771 秒。首屏包含启动与调度，服务和浏览器有并行，样本量小且首次点击内容随版本变化，不能据此定位所有耗时差异或保证线上时延。

尚未做真人可用性验证。未测真人约 10 秒概括、30 秒找到反例，未测实体手机、Safari 或桌面浏览器菜单缩放。未逐人验证真实训练效果，未对全部历史版本逐件跨版重开。完整性保护面向故障与错配，无法防止具备整库重写权限的攻击者。未做长期生产负载验证。

## 6. 命令和交付索引

在仓库现有环境中，Python 3.11.7、Ruff 0.17.4、Node 20.19.5。全量由仓库分片器执行 `python -m pytest -q` 收集与按文件运行，42 个进程。5,125 个节点的收集、执行和完成集合一致，无缺失、无重复、全部通过，前后源码摘要一致。定向 112 通过，Node 25 通过。Ruff 源码范围通过。全仓 `ruff check .` 退出 1，3,117 条既有问题，同范围两次输出逐字节相同，新增 0。`git diff --check` 和暂存检查通过。

```bash
export PATH="$PWD/.venv/bin:$PATH"
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export PYTHONDONTWRITEBYTECODE=1 STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
export W="$(mktemp -d)"
python -m pytest -q tests/integration/test_{highlight_scope_4292,execution_summary_4292,monthly_inventory_429,restriction_provenance_429r,monthly_body_429,monthly_sleep_directions_429r1,monthly_fact_contract}.py
python tools/monthly_pytest_shards.py --output "$W/release" --workers 42
node --test tests/training/strength_calendar_keys_check.cjs tests/training/strength_picker_events_check.cjs
node --check src/healthzip/ui/report_graph.js
node --check src/healthzip/ui/strength_component/workbench.js
python -m ruff check --no-cache src tests tools app.py
python -m ruff check --no-cache . --output-format concise
```

重放时将 `K` 设为原任务包解压绝对路径，`E` 设为本轮合成验收包解压后的 `evidence` 绝对路径。使用空白临时目录和已有的 Chromium 环境，启用 Python 断言。以下命令从仓库根目录运行。旧基线探针预期的退出 1 只用于复现。验收包不含数据库，须由原包重新生成，历史 href 只对当次库有效。

```bash
export K E W
export D="$W/logs" TMPDIR="$W"
mkdir "$D" "$W/base"
git archive fe33f0a8 src tests tools app.py pyproject.toml | tar -x -C "$W/base"
ln -s "$PWD/artifacts" "$W/base/artifacts"
python -B "$K/scripts/verify.py" "$K/baseline" --expect-fe33
python -B "$K/scripts/verify.py" "$K/baseline"
bash "$E/replay.sh" before
bash "$E/replay.sh" final
python tools/monthly_fact_replay.py "$W/before" "$W/final" "$D/audit.json"
python "$E/body-verify235.py" "$W/before" "$W/final" "$D/body.json"
python tools/monthly_link_walk.py "$W/final/matrix" "$D/links" --jobs 8
python tools/recording_combinations.py "$D/grid" --jobs 4
python tools/report_archive_checks.py "$W/before" "$D/archive.json"
python tools/report_archive_browser.py "$W/before" "$D/legacy"
python tools/report_archive_browser.py "$W/before" "$D/retry" --retry
python tools/monthly_fact_browser.py "$W/final" "$D/graph"
python tools/monthly_body_navigation.py "$W/final" "$D/body" --details
python tools/monthly_body_navigation.py "$W/before" "$D/body-old" --legacy
python tools/recording_reliability_browser.py "$D/entry"
python tools/repair_personal_fixture.py --output "$W/synthetic.sqlite3"
python tools/monthly_report_v3_scale.py --source "$W/synthetic.sqlite3" --output "$W/targets.sqlite3"
python tools/report_archive_checks.py "$W/before" "$D/service.json" --benchmark "$W/targets.sqlite3"
python tools/report_archive_browser.py "$W/before" "$D/timing" --benchmark "$W/targets.sqlite3"
```

性能旧版使用相同工具，将 `PYTHONPATH` 的应用、测试及旧工具目录指向 `$W/base`，保留新版工具入口。实际训练浏览器分情景并行，身体入口分批执行。`before/` 和 `final/` 各含 235 份 `month.md`，每案附 `sets.json` 及签发结构。`evidence/pytest/summary.json` 和分片回执可核对完整运行，`changes.patch` 只含基线至交付提交的差异。

## 7. 工作区与回退

原工作区没有暂存改动。保留已有删除的 `HealthZIP_Codex_Master_Redesign_Prompt_20261122.md`、`IMPLEMENTATION_PLAN.md`、`IMPLEMENTATION_STATUS.md`，以及未跟踪的 4 份 PDF、`artifacts/v171_phase0/revision-20261206/` 与 `docs/v171_phase0_audit_revision-20261206.md`。本次只提交以下 49 个代码、测试与工具文件及本说明 `artifacts/decision_430/acceptance.md`。未提交数据库、月报集合、截图、日志、环境与无关变更。

```text
src/healthzip/analytics/muscle_judgment.py
src/healthzip/analytics/report_observations.py
src/healthzip/training/current.py
src/healthzip/training/daily_history.py
src/healthzip/ui/analysis_page.py
src/healthzip/ui/assets/report_graph.css
src/healthzip/ui/assets/theme.css
src/healthzip/ui/report_graph.js
src/healthzip/ui/report_graph.py
src/healthzip/ui/report_jobs.py
src/healthzip/ui/report_observations.py
src/healthzip/ui/review_page.py
src/healthzip/ui/strength_component/workbench.css
src/healthzip/ui/strength_component/workbench.js
src/healthzip/ui/training_bridge.py
src/healthzip/ui/training_context.py
src/healthzip/workflows/month_body_facts.py
src/healthzip/workflows/month_body_review.py
src/healthzip/workflows/monthly_facts.py
src/healthzip/workflows/multi_period.py
src/healthzip/workflows/observation_handoff.py
src/healthzip/workflows/observation_prose.py
src/healthzip/workflows/period_report.py
src/healthzip/workflows/recorded_progress.py
src/healthzip/workflows/report_attempts.py
src/healthzip/workflows/report_catalog.py
src/healthzip/workflows/report_graph.py
src/healthzip/workflows/report_highlights.py
src/healthzip/workflows/report_integrity.py
src/healthzip/workflows/report_objects.py
src/healthzip/workflows/report_reading.py
src/healthzip/workflows/report_synthesis.py
src/healthzip/workflows/report_versions.py
src/healthzip/workflows/work_inventory.py
tests/integration/test_monthly_body_integrity.py
tests/integration/test_monthly_fact_contract.py
tests/integration/test_recording_combinations.py
tests/integration/test_recording_reliability.py
tests/integration/test_recording_sequence.py
tests/integration/test_report_publication_integrity.py
tests/training/strength_picker_events_check.cjs
tools/monthly_body_navigation.py
tools/monthly_fact_browser.py
tools/monthly_fact_replay.py
tools/monthly_link_walk.py
tools/recording_combinations.py
tools/recording_reliability_browser.py
tools/report_archive_browser.py
tools/report_archive_checks.py
```

如需回退，先在独立工作树确认当前提交与待保留的本地变更。以交付文档提交为起点，依次 `git revert <文档提交>`、`git revert 5dec3d3c`、`git revert e4a7614c`，再运行基线回归。不要清空用户工作区或覆盖数据库。4.29.2 不保证能读取新格式，保留 4.30.0 只读检出及已冻结原件。回退不会修正旧签发的既有错误。
