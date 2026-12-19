# HealthZIP 全链路责任与验证

基线 `feat/healthzip-monthly-v3` 的 `4cfb698e`。复现包原件 341 个文件和 31 条清单通过 verify_bundle，独立检出下的 run_probes 返回 1，20 个 inspect，7 个 data_only，0 个 unverified。下列目录均相对仓库外的 `~/hz431-check`。before 为本机修前合成证据。原签发件保留历史语义。

## 责任表

源码相对 src/healthzip。每条链最左为原始权威，右端为投影与失败处置。详细登记见 [记录](reliability_training.md)、[健康与工作位](reliability_ingest.md)、[身体](reliability_body.md)。

| 范围 | 身份、时序、资格 | 计算到消费 | 重验或失效 |
|---|---|---|---|
| T01–02 | 交换来源与场、实例、组 UUID，源版和本地修订分开 | training/exchange 导出、导入、training_import_record → service 事务 → 日历、历史、撤销 | 新版同值推进，旧版重送不得覆盖，父删前核对子项 |
| T03–08 | training_event 事件键、父场子项快照和执行时刻，冲突与实绩分开 | strength_component、training_bridge、offline、模板 → TrainingService → training_context、daily_history、current、review | 已删或越界不写实绩，显示待核，决议和冲突均刷新 |
| T09 | 原组区间、唯一紧邻、手记与推算独立 | service → 历史、顺序复盘、图表 | 重叠或并列不代选 |
| I01–04 | 同步命名空间和实体 ID，设备仅展示，修订到达时间 | incremental → repository、source_revision、ingest_event → 分析与删除 | 版本与批次状态、前缀核验，歧义隔离 |
| I05–08 | Apple UUID、运动起始本地日、样本来源及可见修订，体重限正值 | workouts、workspace_summary、state、body_metrics、body_questions → settings、overview、body_pages、W5 | 修订和时区变化刷新，贡献集独立，同刻分歧不任选 |
| L01–02 | 会话、实例、原组修订和工作组位，热身与尝试类型分开 | longitudinal、question_context、sequence_review → W1–W8、进步、模型、报告 | 保留缺口，按实际顺序和条件限定比较 |
| L03–04 | 目标快照、组位、装片、动作条件、受限时刻 | stopped_sets → annotate_stopped_sets、report_graph._mark → monthly_actions、work_inventory、图表 | 中止不加分母，未证明同条件后续完成则保留待核 |
| W01–02 | 轨迹、执行指标的合格有向端点，安全事件与背景分开 | report_graph、week_brief、report_reading → period_report 安全覆盖 → bind_inventory → 摘要、图、ui/report_observations、下载 | 最后选定对象后才导出链接，周内和上周窗口独立 |
| W03 | 签发目标、条件键、基线 UUID 和版本 | observation_followup、muscle_judgment → 下周、月、练前、observation_handoff | 新实绩、更正、撤销重验，旧导航索引无权决定焦点 |
| B01–03 | 有向训练修订对、各指标修订及可见时刻 | sleep_strength → month_body_review、month_body_facts → report_reading、monthly_facts、review_page | 同对求交，统计、重点、反例分开，区分训练前与回看 |
| H01 | 报告周期、已观察末端、截止、签发和可知时刻 | muscle_judgment._prior_judgments → 请求与 comparison_reading | 先筛业务周期，逆序不得进入请求 |
| H02 | 报告 ID、正文、清单、阅读和具体成员的内容地址 | report_integrity、report_objects → observation_followup、muscle_judgment、period_report 缓存 | 缺损历史排除并提示，核心签发失败回滚 |
| H03 | 持久 input_revision、知识签名及任务所有者 | report_jobs → review_page、phase4_report → 直达、最近、任务 URL、历史 | 同一原文，依赖变化或无法核实另示 |
| H04 | 截止事件清单、紧邻轨迹、任务与概览的确定投影 | recorded_progress、report_synthesis、work_inventory → monthly_facts → 签发事务、页面、下载 | 冻结前校验语义，冻结后验签，坏路由拒绝 |

## 报告方向的基线红测

| 编号 | before 内回执 | 实际首个差异与对照 |
|---|---|---|
| L03 | lift/checks.json | 仅中止的下拉被塞入首个胸区，有完成下拉时归背阔肌 |
| L04 | 同上 | 60→55 与 60→60 均解除，条件摘要未保存杆重 |
| W01 | history/week/*/receipt.json | 3 份周报改了文字仍沿用旧索引，3 份月报均只有第 2 组两端 |
| W02 | week/safety/receipt.json | 末组 7 次受限，安全覆核后还指向两条首组 |
| W03 | week/relay/*/receipt.json、history/carry | 4 例从导航继承首组，有辅助动作时甚至串动作 |
| H01 | history/chronology/{forward,reverse}/result.json | 逆签 11/16 周请求收到 11/23 周，正序能比较，标签用了截止日 |
| H02 | history/carry/flat-{reading,markdown,none} | 两处损坏均重开失败，后续月报仍有旧 ID，正常件可重开 |
| H03 | history/job/result.json | 8→5 后最近任务有提示，URL 无，原文均保留 8 |
| H04 | sign/sign.json | 正常签发和封印后拒绝有效，封印前三项误签并能重开 |
