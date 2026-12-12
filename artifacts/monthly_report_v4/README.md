# HealthZIP 月报 4.17 验收记录

2026 年 12 月 12 日 · [打开前后对照页](index.html) · [检查结果](validation.json) · [软件语义复核](review/audit.md) · [复现步骤](REPRODUCE.md) · [修改文件](source.json)

## 交付范围

应用已在 `feat/healthzip-monthly-v3` 工作区直接修改。HEAD 为 `39379cdf09e58dd7069a54d98abb978f7778c9cb`。逐路径核对 `9b0b3a0ca457fdc44e60ca51150895555ada3954` 到 HEAD，差异只有 README、178 个验收工件和一份文档，产品、测试与工具相同。复现使用 HEAD 隔离副本和用户原包。没有改动原来已删除的三个文件、未跟踪的 PDF 和其他审计材料，没有提交或推送。

**本地事实版通过这里列出的离线、集成、语义和浏览器检查。真实模型完整矩阵仍未验证。** 本轮只用合成训练和身体记录、隔离 SQLite、公开许可测试资料和受控回答。真实模型请求 0，新增预留 0。没有真人、实体手机或长期训练效果数据。

签发版本为 `joint-period-report-4.17.0`，月报摘要 `observation-reading-3`，新摘要的阅读视图 `report-reading-view-5`，事实 `muscle-judgment-facts-1.3.0` 和 `report-observations-3`，模型合同 `muscle-training-judgment-prompt-2.8.0`，签发 `muscle-judgment-issuance-5`，练前回顾 `session-pretraining-review-1.4.0`。普通未归属的训练报告仍保留原有阅读与引证路径。

## 打开月报能得到什么

- [M01 修复前](reports/before/run1/reports/M01.md) 和 [修复后](reports/after/run1/reports/M01.md) 使用相同的实绩。新版先说两项卧推在 16 日达到 12 次、连续两场回落至 10 和 8 次，夹胸 6 场均为 12 次。两次回落前都睡了 450 分钟，405 分钟后却从 9 增至 10 次。下次先核对执行、实际休息和练前疲劳。首屏保留计划、热身和不适条件。全月中位数 9.5 次比两条历史参照高 1.5 次，放在第二层。
- [M04](reports/after/run1/reports/M04.md) 同时显示平板上升与上斜回落，行动先查上斜。指定的参考组只提供对应动作的依据。[M06](reports/after/run1/reports/M06.md) 点明上斜移到夹胸之后才降到 9、8 次，先按计划许可复核顺序。[B05](reports/after/bound1/B05.md) 分开写胸背的日期范围及各自分歧。
- [X01](reports/after/run1/reports/X01.md) 末两场同为 8 次，[X02](reports/after/run1/reports/X02.md) 末次从 8 回到 9，仍低于 12。[X03](reports/after/run1/reports/X03.md) 与 [X04](reports/after/run1/reports/X04.md) 中位数相同，时序相反。[X09](reports/after/run1/reports/X09.md) 只说末次下降。[B04](reports/after/bound1/B04.md) 分器械，[B06](reports/after/bound1/B06.md) 分重量。[B02](reports/after/bound1/B02.md) 只有历史时保留下一次最有用的记录项。
- 同样的推举实绩，在 [X06](reports/after/run1/reports/X06.md) 睡眠两次缩短时，改查下一次睡眠接近平常时的同条件表现。[M07](reports/after/run1/reports/M07.md) 缺身体资料，先补练前疲劳感受。[M08](reports/after/run1/reports/M08.md) 心率随回落上升，先核对状态和安排。[M09](reports/after/run1/reports/M09.md) 点名心率反例，先查动作执行。
- [跨部位实例](reports/after/cross/third_target_counterexample.md) 把卧推和下拉的回落与肩推 11→12 同时呈现。共用的 68→70 bpm 只算一对。第三项反证、重复复合动作、同来源协议、反弹撤销优先级等 12 种结果保持原判。[输入与回执](reports/after/cross/receipt.json)
- [F01](reports/after/run1/reports/F01.md) 只更新平板 8→10，上斜待观察。[F04](reports/after/run1/reports/F04.md) 顺序已变，不更新原条件趋势。[F06](reports/after/run1/reports/F06.md) 一项回升、一项再降，分别复核。签发原组、订正和后续实绩可在导出附录独立查证。

## P0 修复与反例

下表的文件位置相对仓库。训练与报告服务产生事实，展示、下载和可选解释使用同一批冻结记录。受控拒绝只评价发布校验。

| 项目 | 修复前实测 | 修复后及允许通过的对照 | 根因、主要实现与回归 |
|---|---|---|---|
| P0-1 发生时间与末次引用 | [原回执](reports/before/timeline.json) 同日晚场 7 次未阻止按早场 10 次判改善。错峰必填 P3、P6，允许 P5、P6，正确回答无法签发。 | [新回执](reports/after/timeline.json) 保留四场三日，10 为峰值，7 为末次，拒绝整段上升。去掉晚场后能正常判断增加。两份错峰回答均通过，分别指 3、27 日。[行动落点](browser/after-verified/same_day_reversal/390-action.png) | 按日去重与分散取末次造成矛盾。按绝对时刻保留实例、原组和修订，遇并列或无效过渡中断。见 `analytics/report_observations.py` 的 `segment`、`analytics/muscle_judgment.py` 的 `_case`、`ai/muscle_selection_input.py` 与 `ai/muscle_selection_contract.py`。测试为 `test_monthly_reading_revision.py`、`test_monthly_semantic_contract.py`。 |
| P0-2 部位范围 | [原回执](reports/before/scope.json) 以平稳夹胸配单侧变化，漏掉反向任务也能发布两种互斥标题。 | [新回执](reports/after/scope.json) 两种漏选均拒绝。单动作、完整分化和同向正例保留。完整分化见 [M04 受控阅读](model/offline7/M04-1/reading.json)。 | 过去只检查选中的任务。现在先建完整可比范围，再按动作身份、窗口、支持方向与反向任务校验。见 `ai/muscle_selection.py` 的 `_scope_inventory`、`_check_scope`，`ai/muscle_judgment.py` 和 `workflows/muscle_judgment_reading.py`。测试为 `test_monthly_semantic_contract.py`。 |
| P0-3 身体适用范围 | [原回执](reports/before/scope.json) 只判断平板却可引用上斜睡眠。带计划时目标名在 [M01](reports/before/run1/receipt.json) 退化为泛称。 | [新回执](reports/after/scope.json) 拒绝错配，平板自己的配对通过。[带计划目标名](reports/after/run1/receipt.json) 保留胸大肌。多动作共同背景标明归属，不据此直接调整其他动作。 | 保留目标与计划各自的映射，用任务、条件、组位、时间、身体双端与协议共同验证。同源同刻不唯一时保留记录，不任取一条。见 `ai/muscle_body.py`、`ai/muscle_judgment.py` 的 `_case_packet` 与 `analytics/report_observations.py`。测试为 `test_monthly_combined_evidence.py` 和上述语义合同测试。 |
| P0-4 订正与新实绩 | [旧 F05](reports/before/run1/reports/F05.md) 将已标记不适和动作质量受限的订正 6 次与新 10 次判为回升。 | [新 F05](reports/after/run1/reports/F05.md) 保留旧 8、订正 6 和本次 10，原题停止判方向。新实绩可成为另一问题的起点。[结构化跟进](reports/after/run1/results/F05.json) 中没有这段回升。仅数值修正且资格不变仍能比较。 | 旧逻辑只充分检查终点。现在重验两端身份、有效性、条件、归属和到达时间，保留中间实绩。见 `workflows/observation_followup.py` 的 `_update_action` 和 `_prior_higher_record`，`test_monthly_followup_handoff.py`。 |
| P0-5 练前状态与计划 | [原回执](reports/before/pretraining.json) 丢失嵌套自报与实际计划，65 kg 误当原条件。[旧页面](training/browser-before/changed-plan-pain-390.png) 提示可沿用原计划。 | [新回执](reports/after/pretraining.json) 先保留历史 60 kg 的 8→10，再识别计划 65 kg，相关不适时不为复测继续。[新页面](training/browser-06/changed-plan-pain-390.png) 同时显示上斜待观察。正常、疲劳、缺失、未安排、重复实例和超出计划组位有各自分支。 | 衔接生产计划快照与有时点的状态记录，同一适用性判断约束建议和数值候选。见 `analytics/muscle_judgment.py` 的 `_planned_action`、`_session_body`、`training/session_review_facts.py`、`training/daily_decisions.py`、`ui/training_bridge.py` 和 `ui/strength_component/workbench.js`。[练前专项](training/training-proof.md) |

## 页面、来源和版本关系

- 由 `workflows/report_reading.py` 构建统一摘要，`workflows/observation_prose.py` 只从该批事实组织表述。行动链接默认选中首要任务最新实绩。身体链接默认选中对应任务的最近配对，同时保留原来各次记录。中间版本曾先跳到最早组，[首次发现](review/initial/same_day_reversal/390-action.png) 与 [复核结论](review/audit.md) 分开保留。五个落点回归 [修前失败](tests/link-red.log) 和 [修后通过](tests/link-green.log) 均可查。
- [浏览器回执](browser/summary.json) 使用 Chromium 与正式 Streamlit。修前 22 个视图、44 张截图、44 次下载。修后含受控故障及旧版共 28 个视图、176 张截图、54 次下载。268 次原组跳转、20 次行动默认落点、24 个身体配对默认端点、4 个短睡反例端点、10 行跨期原组核实。无脚本错误，冻结内容、分析和签发账目不变。24 次窄屏检查含 320 CSS 像素和 150% 字号。另有 [练前 8 种情境 × 3 种宽度](training/browser-06/receipt.json)。
- M01 历史手机页结论顶部约从 645 移到 167 像素，下一步标题从 1,839 移到 401 像素。历史行动和安全提示底边 533、618，新生成页为 593、678。B05 多部位新生成页行动底边 666，安全提示底边 751。查看 [修前手机](browser/before/M01/390-first-screen.png)、[修后手机](browser/after-verified/M01/390-first-screen.png)、[修前桌面](browser/before/M01/1440-first-screen.png)、[修后桌面](browser/after-verified/M01/1440-first-screen.png)。
- 保存事实先于解释。会话权限、库文件身份、工作区、请求范围、时区、资料修订、计划、历史问题和版本参与核验。解释不能冒用已经改变的输入。新增旧月签发后需要重新检查缓存。相同请求 ID 重试直接重开。见 `workflows/period_report.py`、`ui/report_jobs.py`、`test_monthly_reader_routes.py`。[强制第二阶段失败](browser/after-verified/failure/receipt.json) 时，手机约 1.46 秒出现事实、4.58 秒观察到失败，桌面为 0.96 和 4.66 秒。等待中、失败后及刷新重开均可读，下载字节相同。包含人为延迟，不代表线上模型耗时。
- [4.15](browser/after-verified/4.15/legacy/receipt.json) 与 [4.16](browser/after-verified/4.16/legacy/receipt.json) 各自原库的隔离副本保留旧阅读对象与原下载哈希。最后一轮的默认落点改动只针对新签发，四个旧版视图使用上一轮完整回执。旧报告仍保留原有信息密度。

### 受控解释成功路径

另测 M01 两种宽度的完整两阶段。首次发现精简阅读对象移除轨迹后，页面将具体高点与末段改为“所引记录有升有降”，正文仍有具体数值。[中间轮页面](model/browser-before/390/explanation.png) 与 [中间轮下载](model/browser-before/390/explained.md) 可核对。现在在 `workflows/report_objects.py` 形成精简对象前，从完整已验证记录冻结标题，重开时直接显示。M01、M04、M06 [修前回归](tests/compact-red.log) 与 [修后回归](tests/compact-green.log) 以及 18 个离线位置均检查重开标题。

[手机实测](model/browser/390/receipt.json) 的事实可读、事实下载、解释版本显示和展开解释可读分别为 1.485、1.646、2.542、2.755 秒。[桌面实测](model/browser/1440/receipt.json) 为 1.470、1.689、2.522、2.766 秒。每个宽度使用独立合成库、两个签发编号和相同输入快照。先下载事实版才让内存传输返回受控回答。每次 1 个软件回答、0 修复，8 个下载与各自原文逐字节一致，重开不触发新调用。计时含人为同步与浏览器操作，只用于确认可读顺序。这个批次与故障恢复、18 份离线合同验证各自单列。

## 测试、规模与真实模型边界

- [最终全量](tests/full-05/summary.json) 在固定快照上执行，12 个隔离进程，收集、执行、结束均为 **3,983**，通过 **3,983**，失败、跳过、预期失败、意外通过均为 0。无丢失、重复或未完成测试。逐条身份和每个进程输出保存在 `tests/full-05/`。全量 01 的 24 个失败保留在 [历史回执](tests/full-01/summary.json)，涉及合同升级后的合成测试授权与三个普通阅读回归。只将授权测试绑定到新合同，旧授权仍不适用。02 为 3,975 项，03、04 为新增导航断言和最终浏览器工具后的 3,980 项，05 再加入 3 项解释标题原样重开的回归。各轮互相重叠，不累加。
- [原始输入核对](reports/after/rows.json) 为 30 份 343 行，另有 12 份跨部位 138 行。修复前后各 42 份，逐行对照共 481 行每版，均可重开。新表时间、原组身份和修订另核。解析器只适配时刻、器械档位和消歧显示名。模型字段、历史链接等以各自签发为准。浏览器与重放在独立合成库生成，跨库签发编号和部分导入修订摘要可以不同。
- [组合实测](reports/combined/receipt.json) 含同一训练史的主睡眠、自报疲劳、静息心率、SDNN、体重。线索一致、相互矛盾、缺项、换来源、缺协议、晚到及新增无关呼吸记录均有完整月报，未将 SDNN 替作 RMSSD。加入无关记录时完整下载反映新增数据，部位摘要不变。另留一组顺序改变、两项身体信号同向及同夜新增来源的[封闭复核](tests/holdout.log)，在运行前写下期望，未据此调整实现。
- [静态检查](tests/static.log) 包括 Ruff、JavaScript、Git 空白检查和附件校验。源代码补丁在 HEAD 的临时副本应用后与 47 个工作区文件逐一比对，并检查可逆。[内部核读](review/audit.md) 另从输入定义推导 8 个场景 132 个工作组及 84 行身体配对。配对次数不等于独立夜晚数。
- [模型合同](model/offline7/summary.json) 预登记 M01 至 M09 各两轮，18 份受控正确回答均通过 Schema、签发校验、导出及原样重开。M02、M05 两轮均实际打乱字段顺序，4 对语义一致。全程禁网传输，真实调用和新增额度均为 0，账本前后 SHA-256 同为 `37d0e09c79c2f534759376601ff89d21cb2960236d774618eb73e33ae63daaca`。[基线语义测试](model/before2.txt) 16 项中 14 项失败，[模型专项](model/final-check3.txt) 425 项通过。中间构造器的顺序和绑定错误输出也保留在 tests 目录。
- [边界记录](model/budget_probe.jsonl) 中 74,999 和 75,000 字节通过，75,001 字节在传输前拦截。12 轨 96 点的该份请求达 88,073 字节，仍须拒绝。12 轨 97 点和 13 轨 104 点因截断风险拦截。所有本地事实保留。未更改 120 秒共享模型预算或每报告最多一次修复规则。
- [旧 2.7.1 真实 M01](model/historical-real-2.7.1-M01.md) 是仓库历史单例。[同一旧首答在 2.8.0 的离线重放](model/history-replay/receipt.json) 验证引用与可用范围，明确上斜的身体对照不能直接调整平板。以上均未计为本版真实模型成绩。[完整矩阵仍未验证](model/deferred.json)。

| 独立合成库 | 服务冷生成 | 服务热生成 p95 | 浏览器冷重开 | 浏览器热重开 p95 |
|---|---:|---:|---:|---:|
| [11,680 条身体记录、1,672 组](scale/personal.json) | 6.237 秒 | 0.051 秒 | [1.716 秒](browser/reopen-final/personal.json) | 0.594 秒 |
| [同量身体记录、2,599 组](scale/targets.json) | 23.591 秒 | 0.088 秒 | [0.697 秒](browser/reopen-final/targets.json) | 0.305 秒 |

两套库分别用相同的两年合成输入构造。每项 1 冷和 30 热，p95 取热样本升序第 29 个。目标月份另核 918 个原组及修订。浏览器从点击历史打开至冻结身份出现并空闲，下载在计时之外。62 次重开均再下载并和签发字节核对。重开冷 3 秒、热 p95 1 秒的要求均满足。生成没有时限。规模测量未引入外部知识库、未清系统页缓存，不能推及真实模型或完整大型知识库。首次启动规模浏览器时缺少动态库路径，已保存[环境失败回执](tests/scale-driver-attempt.log)，指定已有运行库后实测。下拉框工具早期错误读取段落文本的[失败记录](tests/selector-attempt.log) 保留，改读控件值后完整复测。

## 仍有的限制与回滚

- 用户是否理解得更准确、查证是否更快仍待真人验证。已交付 [随机平衡盲读材料与空表](blind/README.md)，未联系读者。浏览器使用 Chromium 模拟尺寸，未做实体设备和专业训练效果验证。无可靠局部测量时不从工作组、体重或体成分推断某块肌肉变化。
- M04、B05 的短睡反例细节需展开。窄屏选择框有时看不全长选项，完整内容在下方。部分数值行的单位需结合来源辨认。同日行动句的精确时刻见首段与原组。M07 有少量重复措辞，部分中文与数字之间仍有多余空格。超出安全投影时仅保留本地分析，真实模型对复杂冲突输入的表现未知。
- 未做破坏性数据迁移。回滚前保存当前完整库与工作区的独立备份，保留 4.17 阅读环境供本版签发重开。可从 `39379cd` 创建独立旧版工作树，配合升级前数据库副本恢复原阅读路径。不要用旧程序覆盖新库或撤销其他人的工作。补丁反向检查只在干净副本执行，正式回滚需先核对本地增量。旧代码对新格式的读取不作保证。
