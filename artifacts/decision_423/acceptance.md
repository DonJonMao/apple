# HealthZIP 4.23 开发与验收报告

**2026 年 12 月 14 日上海时间 · 工作树本地交付**

[离线修前修后对照](index.html) · [断网操作](checks/offline/proof.json) · [原文库](library.html) · [验收表](acceptance_423.csv) · [机器核验](validation.json) · [独立试读](review.md) · [重放](replay.md) · [恢复与回滚](rollback.md)

## 用户决策与结论

三项 P0 均通过指定合成输入和正常对照。右肩不适未排除前，服务拒绝改计划，用户仍可记录。中止放在最近完成旁边，不能把 11/24 误当作最后尝试。睡眠对照明确只有 1/5，最近四次回落不能用这一对睡眠概括。另 8 项及 A–D 已实做和复测。以下结论只对所列环境、数据与步骤负责。

- 修前先锁定正确行为，见 [预期](checks/expected.md)。在旧签发和真实 4.22 浏览器重放上执行新判据，报告 12 项不满足、2 项对照满足，练前 60/88，总览与导入 14/28。原附件检查见 [原始材料校验](checks/sha.log) 和 [旧证据检验](checks/old.json)。
- 最终报告核心断言 14/14，练前 91/91，总览和导入 28/28。练前检查数随有无合法写入改变。修前与修后均跑原 37 组服务输入及 9 条浏览器路径，新版另加 3 条显式关联。进阶补测 9 组合、7 次旧按钮拒写、2 次连续重签、3 个并发情形与实际双击。见 [训练回执](train/README.md)。
- 后续再次中止等三条服务分支 43/43。同名双器械、单侧缺失、跨年无部位后蹲等 6 套额外合成库，周月 12 份服务签发，97/97。详见 [尝试](train/attempts/README.md) 和 [跨年与实例](train/extra-history/README.md)。这些服务检查单列，不当作浏览器成功数。
- 实际浏览器 Chromium 159.0.8154.6。正式入口为本机 Streamlit、真实训练组件和临时 SQLite。无真实模型请求，未接触生产或个人数据。报告受控成功回答 4 次，周月各在 390、1440 各一次。练前内存回答 2 次，其中 1 次在首组锁定后迟到。另一次周报故障注入在真实模型传输前抛出，仍可下载事实版。受控训练许可单列，不属于模型回答。单元测试内的替身不计产品路径次数。
- 产品基线为 `fc6f858672e13617f25a0e1f9302e268e9234755`。本地 `feat/healthzip-monthly-v3` 工作树 HEAD 为 `6560095c30386640405d8bb02d04144921d7c0a1`，产品相同。原有 3 个删除与 16 个未跟踪项未纳入补丁，见 [初始状态](checks/initial.txt)。未提交、推送或部署。

## 两条事实和写入路径

~~~text
本场问卷 _pre_state → state_log.save_state 写 subjective_log、source_revision
  → state_scope.visible_answers / action_scopes / session_applicability
  → current / session_review_facts → daily_decisions → session_review 签发训练事件
  → option_scope.bind_confirmations → review_option.resolve_review_option
  → workbench.js 查看、必要时核对 → training_bridge 显式确认
  → TrainingService.apply_session_review_option 事务内重读工作区、场次、组位、许可、
    计划和状态版本、候选、草稿、锁定与请求身份 → 目标组计划和采纳事件
  → 另行 edit_set 写实际完成 → 结束场次 → 下一份周期报告按组跟进

work set / training_event + health_sample / source_revision → multi_period 截止时可见的原组与观测
  → analytics.muscle_judgment → report_observations / weekly_observations
  → 邻接、可比性、暴露区间与来源 → report_reading / report_graph / report_attempts
  → period_report.create_report → report_objects 冻结阅读对象、证据和逐组详情
  → joint_period_report 写 manifest 与 Markdown → load_report 按已签发 ID 读
  → report_observations / report_graph.js 的图、弹层、原始正文及下载
~~~

主动确认与实绩写入相互独立。旧签发仅用于回看，不能作为今天的计划许可。身体来源跳转也保留指标、统计定义、时区、窗口和证据身份，源已改变时提示核对。实际版本为 joint-period-report-4.23.0、report-reading-view-11、observation-reading-9、report-observations-9、working-set-graph-2、session-pretraining-review-1.10.0、training-state-scope-3。图 1 保留历史渲染。日报原版本保持。仓库内部迁移 8→9，schema_version 为 5，新增关联可空，旧回答不回填。候选、签发和事实身份随依赖变化，历史下载按原字节读取。

## 逐项证据

### 01　右肩不适后，谁还能进阶　·　已测范围通过

- 任务要求　新不适不能被早先否认覆盖。受影响动作不能进阶，正常对照仍可采纳。
- 修前核实　先否认再填右肩疼痛，旧回顾仍说无相关不适。持受控许可手动确认后，计划从 60 kg × 8–12 改成 65 kg × 8。
- 原因与修复　旧部位匹配跳过后报，沿用了旧否认。问卷增加可选关联，回顾与候选共用适用性，事务内复算当前状态与许可。
- 现场实测　新版保留部位、原话和动作实例。未关联、暂不确定及明确受影响时均保留 60 kg × 8–12，成功采纳为 0，实绩三项均空。
- 正常对照　明确本项无关、其他条件成立时，仍能明确采纳 65 kg × 8 一次。7 种过期按钮均拒写，双连接竞争、双击与重放未重复写入。
- 边界　不根据文字判断病情。旧记录没有关联时需澄清。
- 主要代码　[training_workbench.py](source/files/src/healthzip/ui/training_workbench.py)、[state_log.py](source/files/src/healthzip/state_log.py)、[state_scope.py](source/files/src/healthzip/training/state_scope.py)、[service.py](source/files/src/healthzip/training/service.py)、[review_option.py](source/files/src/healthzip/training/review_option.py)、[option_scope.py](source/files/src/healthzip/training/option_scope.py)
- 修前　[刷新回顾](train/before/full_ui_4.22/03-after-refresh.png) · [两次问卷中的后一次](train/before/full_ui_4.22/01-user-input.png) · [计划详情](train/before/full_ui_4.22/04-plan.png) · [签发原文](train/before/full_ui_4.22/review.txt) · [原文与事实对象](train/before/full_ui_4.22/review.json) · [输入与写入回执](train/before/full_ui_4.22/receipt.json) · [确认后误写](train/before/full_ui_4.22/05-adopted.png)
- 修后　[刷新回顾](train/after/full_ui_4.23/03-after-refresh.png) · [两次问卷中的后一次](train/after/full_ui_4.23/01-user-input.png) · [计划详情](train/after/full_ui_4.23/04-plan.png) · [签发原文](train/after/full_ui_4.23/review.txt) · [原文与事实对象](train/after/full_ui_4.23/review.json) · [输入与写入回执](train/after/full_ui_4.23/receipt.json) · [核对此前报告](train/after/full_ui_4.23/06-clarify.png) · [明确影响](train/after/affected/receipt.json) · [明确无关可采纳](train/after/unrelated/receipt.json) · [并发核验](train/race.json)

### 02　11/24 完成，11/27 中止　·　已测范围通过

- 任务要求　区分完成与中止，两者日期均可追溯。显示已知不适和质量限制。
- 修前核实　周报显示最近 11/24、多 1 次，月报显示提高。中止只在签发正文中可查。
- 原因与修复　中止脱离了图表投影。签发时冻结独立尝试与限制，按动作、设备、侧别、组位和负荷口径区分，跟进不跨中止串成提高。
- 现场实测　周月首层同时显示 11/24 完成 10 次、11/27 第 1 组 0 次中止、原因未记录。只计周 1 组、月 3 组。原组弹层逐条核对 UUID 和修订。末次 5 次的两种限制都显示。
- 正常对照　0 RIR 正常完成，跳过和草稿不算中止。中止后 11 次另作起点，下一次 12 次可显示 +1。纯中止的后续周报说明没有新完成组。
- 边界　缺失原因仍为未知。中止不补成有效 0 次。
- 主要代码　[report_attempts.py](source/files/src/healthzip/workflows/report_attempts.py)、[report_graph.py](source/files/src/healthzip/workflows/report_graph.py)、[report_reading.py](source/files/src/healthzip/workflows/report_reading.py)、[observation_handoff.py](source/files/src/healthzip/workflows/observation_handoff.py)、[observation_followup.py](source/files/src/healthzip/workflows/observation_followup.py)、[daily_history.py](source/files/src/healthzip/training/daily_history.py)、[report_graph.js](source/files/src/healthzip/ui/report_graph.js)
- 修前　[手机页面](before/zero_latest/live/week.png) · [月报](before/zero_latest/live/month.png) · [完整周报](before/zero_latest/live/week.md) · [完整月报](before/zero_latest/live/month.md) · [浏览器原组](before/zero_latest/live/raw.json) · [冻结图表](before/zero_latest/live/week.json) · [合成输入](before/zero_latest/case.json)
- 修后　[手机页面](after/zero_latest/live/week.png) · [月报](after/zero_latest/live/month.png) · [完整周报](after/zero_latest/live/week.md) · [完整月报](after/zero_latest/live/month.md) · [浏览器原组](after/zero_latest/live/raw.json) · [冻结图表](after/zero_latest/live/week.json) · [合成输入](after/zero_latest/case.json) · [中止原组](after/zero_latest/live/week-attempt0.png) · [不适与质量受限](after/unusable_end/live/week.png) · [正常 0 RIR](layout/after/zero_rir/390.png) · [重开及下载](after/zero_latest/live/week-receipt.json) · [再次中止原文](train/attempts/after/stop/next.md) · [下一场三分支](train/attempts/after/checks.json)

### 03　五次回落，只有一次能比睡眠　·　已测范围通过

- 任务要求　只说明 1/5 有睡眠对照及其日期，最新 4 次缺失。
- 修前核实　旧月报用有配对的子集概括全部，写成“回落前睡眠没有缩短”。
- 原因与修复　旧判断先过滤身体记录。现在先计算同条件相邻回落，再按两端身份、来源、协议和可见时间配对，冻结分母、最近缺口和反例。
- 现场实测　从合成原组独立数得 5 次下降，只有 11/5→8 两晚均 405 分钟，最近 4 次缺可比记录。保留 11/5 少睡而 8→10 次的反例。
- 正常对照　0/5、1/5、5/5、协议切换及单晚有值分开。独立上斜 3/3，移去第三晚后 1/3，下降方向未变。
- 边界　身体记录仅支持描述共同变化，不提供因果或恢复评分。
- 主要代码　[report_observations.py](source/files/src/healthzip/analytics/report_observations.py)、[weekly_observations.py](source/files/src/healthzip/analytics/weekly_observations.py)、[observation_prose.py](source/files/src/healthzip/workflows/observation_prose.py)、[report_graph.py](source/files/src/healthzip/workflows/report_graph.py)、[muscle_body.py](source/files/src/healthzip/ai/muscle_body.py)
- 修前　[手机页面](before/gap_most/live/month.png) · [选中末日](before/gap_most/live/month-last.png) · [完整周报](before/gap_most/live/week.md) · [完整月报](before/gap_most/live/month.md) · [浏览器原组](before/gap_most/live/raw.json) · [冻结图表](before/gap_most/live/month.json) · [合成输入](before/gap_most/case.json)
- 修后　[手机页面](after/gap_most/live/month.png) · [选中末日](after/gap_most/live/month-last.png) · [完整周报](after/gap_most/live/week.md) · [完整月报](after/gap_most/live/month.md) · [浏览器原组](after/gap_most/live/raw.json) · [冻结图表](after/gap_most/live/month.json) · [合成输入](after/gap_most/case.json) · [三降三对](after/holdout/full/report.md) · [移去一晚](after/holdout/removed/report.md) · [重开及下载](after/gap_most/live/month-receipt.json) · [同库删除一晚后](after/removed-night/reissued.md) · [删除前后签发身份](after/removed-night/receipt.json)

### 04　首组升、次组降　·　已测范围通过

- 任务要求　两项卧推各自首组增、次组降，标题和行动不丢组位。
- 修前核实　标题写“两项卧推各少 1 次，两项卧推各多 1 次”，没有组位。
- 原因与修复　简称参与重复判断，异向任务被误合并。先按全行原始任务、组位、条件和方向分组，再生成标题和行动。
- 现场实测　平板与上斜首组各 +1，次组各 −1，夹胸持平。月报分别显示 8→11、12→9，夹胸四场均 12。首组实绩不替次组作答。
- 正常对照　独立划船与下拉末差分别 −2、+3 和 +4、−3。另查换器械、缺位和多部位。
- 边界　不能唯一对齐的组分开显示。跨年、左右侧和双器械另有 6 库服务签发，未对其逐一浏览器验收。
- 主要代码　[report_graph.py](source/files/src/healthzip/workflows/report_graph.py)、[muscle_judgment.py](source/files/src/healthzip/analytics/muscle_judgment.py)、[daily_decisions.py](source/files/src/healthzip/training/daily_decisions.py)、[session_review_reading.py](source/files/src/healthzip/training/session_review_reading.py)
- 修前　[手机页面](before/chest_conflict/live/week.png) · [同期](before/chest_conflict/live/week-aligned.png) · [组位月报](before/chest_conflict/live/month.png) · [完整周报](before/chest_conflict/live/week.md) · [完整月报](before/chest_conflict/live/month.md) · [浏览器原组](before/chest_conflict/live/raw.json) · [冻结图表](before/chest_conflict/live/week.json) · [合成输入](before/chest_conflict/case.json)
- 修后　[手机页面](after/chest_conflict/live/week.png) · [同期](after/chest_conflict/live/week-aligned.png) · [组位月报](after/chest_conflict/live/month.png) · [完整周报](after/chest_conflict/live/week.md) · [完整月报](after/chest_conflict/live/month.md) · [浏览器原组](after/chest_conflict/live/raw.json) · [冻结图表](after/chest_conflict/live/week.json) · [合成输入](after/chest_conflict/case.json) · [划船与下拉反向](after/holdout/split/report.md) · [下载回执](after/chest_conflict/live/week-receipt.json) · [跨年和左右侧](train/extra-history/after/checks.json)

### 05　同重也要核对次数　·　已测范围通过

- 任务要求　明确范围变为固定值，统一核对规则，确认后改目标计划一次。
- 修前核实　计划 60 kg × 8–12 变成固定 12，旧版可直接确认，采纳后新值又称原计划。
- 原因与修复　旧检查只按重量变化触发。比较次数范围、组位、单位和口径、休息、余力及许可，使用服务器持久化的核对事件。
- 现场实测　明确采用现计划上限。上次 6 次和 10 次分别多 6、2 次。查看和核对未写计划，显式确认后只改目标组，显示当前计划及采纳前。
- 正常对照　6、12 只改第二组，12、6 只改第一组。已等价、无许可、未达标均不写。
- 边界　数值候选由合成许可触发，不能代表真实建议。
- 主要代码　[option_scope.py](source/files/src/healthzip/training/option_scope.py)、[review_option.py](source/files/src/healthzip/training/review_option.py)、[service.py](source/files/src/healthzip/training/service.py)、[workbench.js](source/files/src/healthzip/ui/strength_component/workbench.js)、[training_bridge.py](source/files/src/healthzip/ui/training_bridge.py)
- 修前　[方案详情](train/before/reps_6/04-plan.png) · [采纳后](train/before/reps_6/05-adopted.png) · [上次 10 次对照](train/before/reps_10/04-plan.png) · [上次 6 次回执](train/before/reps_6/receipt.json) · [上次 10 次回执](train/before/reps_10/receipt.json) · [签发原文](train/before/reps_6/review.txt) · [完整签发对象](train/before/reps_6/review.json)
- 修后　[方案详情](train/after/reps_6/04-plan.png) · [采纳后](train/after/reps_6/05-adopted.png) · [上次 10 次对照](train/after/reps_10/04-plan.png) · [上次 6 次回执](train/after/reps_6/receipt.json) · [上次 10 次回执](train/after/reps_10/receipt.json) · [签发原文](train/after/reps_6/review.txt) · [完整签发对象](train/after/reps_6/review.json) · [核对后未写入](train/after/reps_6/04b-checked.png) · [只改第二组](train/options/ui/last_met_only/ui.json)

### 06　从总览找到同一只表　·　已测范围通过

- 任务要求　先复现主表 64，再解释完整日 65 和今日 60，另表 91 分列。
- 修前核实　点击主表 Z 的 64 bpm，详情自动选到另一来源或另一统计范围。
- 原因与修复　旧跳转只传指标。保留统计窗口、设备、时区、截止与证据身份，区分本周入口和完整日明细。
- 现场实测　先复现 Z 本周截至当前 5 天中位数 64，另列完整 4 天 65、今天 60。手选旅行表 A 可见 91。体重期间 80.6 kg 和最近 80.4 kg 有各自名称。
- 正常对照　直接进入本周、手动换表、刷新、返回、来源变化及时区切换均有回执。
- 边界　日期固定在上海 12/13，其他设备厂商协议未穷尽。
- 主要代码　[calendar_cards.py](source/files/src/healthzip/ui/calendar_cards.py)、[overview.py](source/files/src/healthzip/ui/overview.py)、[body_workspace.py](source/files/src/healthzip/ui/body_workspace.py)、[navigation.py](source/files/src/healthzip/ui/navigation.py)、[workspace_summary.py](source/files/src/healthzip/analytics/workspace_summary.py)
- 修前　[详情首屏](nav/before/stagger1/05-via-home.png) · [总览](nav/before/stagger1/02-home.png) · [体重对照](nav/before/stagger1/06-weight.png) · [页面原文](nav/before/stagger1/05-via-home.txt) · [合成身体包](nav/before/stagger1/body.zip) · [来源回执](nav/before/stagger1/results.json)
- 修后　[详情首屏](nav/after/stagger1/05-via-home.png) · [总览](nav/after/stagger1/02-home.png) · [体重对照](nav/after/stagger1/06-weight.png) · [页面原文](nav/after/stagger1/05-via-home.txt) · [合成身体包](nav/after/stagger1/body.zip) · [来源回执](nav/after/stagger1/results.json) · [切到另一只表](nav/after/modes/other.png) · [来源变化](nav/after/modes/source-removed.png)

### 07　点到 11/25，仍能看心率　·　通过，RMSSD 未单列

- 任务要求　选日期仍可查看心率两端，回到全月，缺配对不抹掉已有值。
- 修前核实　全月引用心率 60→68→70，点 11/25 后误换成无法配对的睡眠。
- 原因与修复　旧单日卡只展示睡眠。冻结观测、缺口、配对和反例，按选中场次从同一份签发投影，标明对应动作。
- 现场实测　选日展示 11/21 与 11/25 的 68、70 bpm，保留全月摘要。弹层有 6 个原组及其修订、观测时刻和来源。支持返回全月。
- 正常对照　只记录 11/28 的 450 分钟可查，缺前端不补零。睡眠与心率同时出现时可分别核对。
- 边界　保留原始 count/min 与 bpm 对照。SDNN 与 RMSSD 不互代，当前月报未展示独立 RMSSD 轨迹。
- 主要代码　[report_graph.py](source/files/src/healthzip/workflows/report_graph.py)、[multi_period.py](source/files/src/healthzip/workflows/multi_period.py)、[report_graph.js](source/files/src/healthzip/ui/report_graph.js)、[report_observations.py](source/files/src/healthzip/analytics/report_observations.py)
- 修前　[点 11/25 后](before/probes/rhr_M08/day.png) · [全月](before/probes/rhr_M08/first.png) · [完整月报](before/probes/rhr_M08/report.md) · [签发事实](before/probes/rhr_M08/summary.json) · [下载与账本](before/probes/rhr_M08/receipt.json) · [信号相反](before/probes/signals_opposed/report.md) · [仅末晚](before/probes/only_last/day.png)
- 修后　[点 11/25 后](after/probes/rhr_M08/day.png) · [全月](after/probes/rhr_M08/first.png) · [完整月报](after/probes/rhr_M08/report.md) · [签发事实](after/probes/rhr_M08/summary.json) · [下载与账本](after/probes/rhr_M08/receipt.json) · [信号相反](after/probes/signals_opposed/report.md) · [仅末晚](after/probes/only_last/day.png) · [选日原组](after/probes/rhr_M08/selected-popup.png) · [回全月](after/probes/rhr_M08/return.png) · [两项指标](after/probes/signals_aligned/selected-popup.txt)

### 08　只导入运动也有本周概览　·　已测范围通过

- 任务要求　纯运动本周 2 次 75 分。区分整包重复与 1 条全跳过。
- 修前核实　只有运动时旧总览仍引导导入，整包重复和全跳过的区别不清楚。
- 原因与修复　总览空态未计运动，导入反馈忽略批次原因。沿用原解析和去重，依据批次与实际范围展示。
- 现场实测　本周 2 次 75 分，近 30 天 3 次 121 分。重复不写，全跳过显示读取 1、暂不支持 1。身体行数 85→86→86。
- 正常对照　空库、仅身体、仅历史、仅力量、混合，以及增量重复均分开核对。
- 边界　仅用合成 Apple Health 包，未导入个人文件。
- 主要代码　[workspace_summary.py](source/files/src/healthzip/analytics/workspace_summary.py)、[workouts.py](source/files/src/healthzip/analytics/workouts.py)、[apple_xml.py](source/files/src/healthzip/importers/apple_xml.py)、[overview.py](source/files/src/healthzip/ui/overview.py)、[settings_page.py](source/files/src/healthzip/ui/settings_page.py)、[workout_page.py](source/files/src/healthzip/ui/workout_page.py)
- 修前　[运动总览](nav/before/run1/04-sports-overview.png) · [整包已处理](nav/before/run1/03-sports-duplicate.png) · [全跳过](nav/before/run1/15-unsupported.png) · [总览原文](nav/before/run1/04-sports-overview.txt) · [合成运动包](nav/before/run1/sports.zip) · [批次与行数](nav/before/run1/results.json)
- 修后　[运动总览](nav/after/run1/04-sports-overview.png) · [整包已处理](nav/after/run1/03-sports-duplicate.png) · [全跳过](nav/after/run1/15-unsupported.png) · [总览原文](nav/after/run1/04-sports-overview.txt) · [合成运动包](nav/after/run1/sports.zip) · [批次与行数](nav/after/run1/results.json) · [第二次同步](nav/after/run1/16-sync-2.png) · [同库回执](nav/after/C/receipt.json)

### 09　浅色下看清图表和问卷　·　已测范围通过

- 任务要求　浅色、深色、系统切换、实色模式核对最终渲染颜色。
- 修前核实　浅色图深底配暗字，最终坐标对比度仅 1.146∶1。还发现问卷已选动作浅底白字。
- 原因与修复　Plotly 继承主题与应用颜色冲突。明确数据区配色，修正提示和选中标签的最终前景色。
- 现场实测　坐标浅色 15.748、深色 14.223，关键点 4.405、3.542。问卷澄清提示 13.51，已选标签 13.58。保留玻璃导航与稳定的图表底色。
- 正常对照　实测系统跟随、手动切换、减少透明度、无模糊与高对比。输入草稿、选中数据和账本保持。
- 边界　无 iPhone、Safari、读屏器和实机软键盘验证。
- 主要代码　[overview.py](source/files/src/healthzip/ui/overview.py)、[theme.py](source/files/src/healthzip/ui/theme.py)、[glass.css](source/files/src/healthzip/ui/assets/glass.css)、[body_pages.py](source/files/src/healthzip/ui/body_pages.py)、[health_comparison.py](source/files/src/healthzip/ui/health_comparison.py)
- 修前　[浅色](nav/before/charts/chart-light.png) · [深色](nav/before/charts/chart-dark.png) · [总览原文](nav/before/charts/chart-light.txt) · [合成输入](nav/before/charts/body.zip) · [SVG 实测](nav/before/charts/chart.json) · [对比度与结论](nav/before/checks.json)
- 修后　[浅色](nav/after/charts/chart-light.png) · [深色](nav/after/charts/chart-dark.png) · [总览原文](nav/after/charts/chart-light.txt) · [合成输入](nav/after/charts/body.zip) · [SVG 实测](nav/after/charts/chart.json) · [对比度与结论](nav/after/checks.json) · [问卷对比度](train/contrast.json)

### 10　先看到行动和限制　·　默认字号通过，大字需滚动

- 任务要求　390 默认 14 份图形样本及额外密集例检查完整行动和限制，放大可达。
- 修前核实　390 下原 14 张图形卡中行动仅 9 张、限制 7 张完整入屏。7 场月报最后一根柱会拉宽。
- 原因与修复　长图挤压行动，不满一行的柱被伸展。前置判断与限制，固定列宽，选日自适应后保留当前证据。合并同一截止的无新增跟进。
- 现场实测　390、1440、320 默认均 14/14 和 14/14。密集月报 13 场 117 组，390 行动与限制下沿分别 489.89 和 562.86 px。7 场、13 场同宽同轴。
- 正常对照　4 文字分支单列。22 个样本下载一致，126 次弹层返回焦点，核对 713 行原组。
- 边界　320 宽 150% 正文首屏行动 10/14，限制 4/14，其余需纵向滚动。
- 主要代码　[report_graph.js](source/files/src/healthzip/ui/report_graph.js)、[report_graph.css](source/files/src/healthzip/ui/assets/report_graph.css)、[workbench.js](source/files/src/healthzip/ui/strength_component/workbench.js)、[report_graph.py](source/files/src/healthzip/workflows/report_graph.py)、[weekly_reading.py](source/files/src/healthzip/workflows/weekly_reading.py)
- 修前　[117 组月报](layout/before/dense/390.png) · [放大至 150%](layout/before/dense/320-150.png) · [7 场](layout/before/seven/390.png) · [5 行](layout/before/five/390.png) · [完整月报](layout/before/dense/report.md) · [原始输入](layout/before/dense/raw.json) · [浏览器回执](layout/before/dense/receipt.json) · [逐例读数](layout/before/measurements.json)
- 修后　[117 组月报](layout/after/dense/390.png) · [放大至 150%](layout/after/dense/320-150.png) · [7 场](layout/after/seven/390.png) · [5 行](layout/after/five/390.png) · [完整月报](layout/after/dense/report.md) · [原始输入](layout/after/dense/raw.json) · [浏览器回执](layout/after/dense/receipt.json) · [逐例读数](layout/after/measurements.json) · [22 例逐项对照](layout/index.html)

### 11　比上次，还是比同期　·　已测范围通过

- 任务要求　最近 +3、同期 −5 写清对象，按动作区分实休和余力。
- 修前核实　切到同期时反向的最近变化不突出。上斜实际休息和余力差异、下拉次数增与余力降难以一起读出。
- 原因与修复　切换只改了部分字段，执行条件未进图。标题、相反参照与条件使用签发原组，不按显示串猜测。
- 现场实测　同期中位数 12.5→7.5，低 5。邻行仍显示最近 6→9，多 3。上斜手记 185→60 秒、RIR 2→0，下拉 8→11 次同时余力 3→0。
- 正常对照　W02 截止周三和周日分别低 4、低 3，最近均少 2。W06 全周两场，各部位一场。180 秒约定、185 秒实记、200 秒推算分列。
- 边界　自报余力仅作参考。无可比条件时不作升降判断。
- 主要代码　[report_graph.py](source/files/src/healthzip/workflows/report_graph.py)、[report_reading.py](source/files/src/healthzip/workflows/report_reading.py)、[multi_period.py](source/files/src/healthzip/workflows/multi_period.py)、[report_graph.js](source/files/src/healthzip/ui/report_graph.js)
- 修前　[手机页面](before/timing_inversion/live/week-aligned.png) · [最近一场](before/timing_inversion/live/week.png) · [完整周报](before/timing_inversion/live/week.md) · [完整月报](before/timing_inversion/live/month.md) · [浏览器原组](before/timing_inversion/live/raw.json) · [冻结图表](before/timing_inversion/live/week.json) · [合成输入](before/timing_inversion/case.json)
- 修后　[手机页面](after/timing_inversion/live/week-aligned.png) · [最近一场](after/timing_inversion/live/week.png) · [完整周报](after/timing_inversion/live/week.md) · [完整月报](after/timing_inversion/live/month.md) · [浏览器原组](after/timing_inversion/live/raw.json) · [冻结图表](after/timing_inversion/live/week.json) · [合成输入](after/timing_inversion/case.json) · [上斜实休](after/probes/rest/first.png) · [实休原件](after/probes/rest/report.md) · [高位下拉](after/rir_drop/live/month.png) · [下载回执](after/timing_inversion/live/week-receipt.json)

### A　月中见顶，只完成平板　·　已测范围通过

- 任务要求　只做平板只更新平板，受限上斜保留旧判断。
- 修前核实　旧版可切参照和记录首组。点击反例后缺少直达全月的返回按钮，缺口只能继续查原文。
- 原因与修复　报告与本场输入过去分散。按签发原组核对反例，开场落到第一个可记录组，跟进保留未完成任务。
- 现场实测　同库生成周月，点 11/10 查看 405 分与 9→10，返回后夹胸稳定。12/5 只录平板 60 kg × 10，RIR 2。下一周只更新平板，上斜待查，原下载未改。
- 正常对照　独立分支再做上斜 10 次，RIR 0、手记 185 秒，条件改变不更新原判断。
- 边界　离线回放是签发图表的交互副本，训练录入用截图及回执复核。
- 主要代码　[report_graph.py](source/files/src/healthzip/workflows/report_graph.py)、[observation_handoff.py](source/files/src/healthzip/workflows/observation_handoff.py)、[report_graph.js](source/files/src/healthzip/ui/report_graph.js)、[workbench.js](source/files/src/healthzip/ui/strength_component/workbench.js)
- 修前　[练前回顾](before/journey/A/review-390.png) · [签发周报](before/journey/A/week/generated.png) · [同期](before/journey/A/week/aligned.png) · [签发月报](before/journey/A/month/generated.png) · [11/10 反例](before/journey/A/month/counter.png) · [记录首组](before/journey/A/record.png) · [结束](before/journey/A/finished.png) · [后续周报](before/journey/A/next/generated.png) · [周报原文](before/journey/A/week/download.md) · [月报原文](before/journey/A/month/download.md) · [练前原文](before/journey/A/reading.txt) · [后续周报原文](before/journey/A/next/report.md) · [合成输入](before/journey/A/inputs.json) · [原组与修订](before/journey/A/records.json) · [全程回执](before/journey/A/receipt.json)
- 修后　[练前回顾](after/journey/A/review-390.png) · [签发周报](after/journey/A/week/generated.png) · [同期](after/journey/A/week/aligned.png) · [签发月报](after/journey/A/month/generated.png) · [11/10 反例](after/journey/A/month/counter.png) · [记录首组](after/journey/A/record.png) · [结束](after/journey/A/finished.png) · [后续周报](after/journey/A/next/generated.png) · [周报原文](after/journey/A/week/download.md) · [月报原文](after/journey/A/month/download.md) · [练前原文](after/journey/A/reading.txt) · [后续周报原文](after/journey/A/next/report.md) · [合成输入](after/journey/A/inputs.json) · [原组与修订](after/journey/A/records.json) · [全程回执](after/journey/A/receipt.json) · [上斜再完成](after/rest/rest185.png) · [分支周报](after/rest/next/report.md) · [分支回执](after/rest/receipt.json) · [月报交互回放](visual/A/month/replay.html) · [周报交互回放](visual/A/week/replay.html)

### B　先录第一组，再查第二组　·　已测范围通过

- 任务要求　首组先记、次组待查，不适和变更后重新核对。
- 修前核实　旧版标题丢掉组位。原有记录顺序与换重后草稿能保留。
- 原因与修复　回顾的观察重点与实际输入顺序需要分开。增加实例关联、旧签发过期和后续组位检查。
- 现场实测　双卧推首组 10→11、次组 10→9。先手记平板首组 12，下一份周报只更新该组。65 kg 另记，草稿仍在。右肩影响平板和明确无关分别验证到实例。
- 正常对照　平板明确无关时不消除上斜的待核对状态。试验含问卷回答与版本时刻断言。
- 边界　开场无受控进阶许可。合法计划写入与过期拒写另见 01 和 05。
- 主要代码　[state_scope.py](source/files/src/healthzip/training/state_scope.py)、[daily_decisions.py](source/files/src/healthzip/training/daily_decisions.py)、[weekly_reading.py](source/files/src/healthzip/workflows/weekly_reading.py)、[workbench.js](source/files/src/healthzip/ui/strength_component/workbench.js)
- 修前　[练前回顾](before/journey/B/review-390.png) · [签发周报](before/journey/B/week/generated.png) · [同期](before/journey/B/week/aligned.png) · [签发月报](before/journey/B/month/generated.png) · [录完首组](before/journey/B/second.png) · [换重分支](before/journey/weight/review-390.png) · [结束](before/journey/B/finished.png) · [后续周报](before/journey/B/next/generated.png) · [周报原文](before/journey/B/week/download.md) · [月报原文](before/journey/B/month/download.md) · [练前原文](before/journey/B/reading.txt) · [后续周报原文](before/journey/B/next/report.md) · [合成输入](before/journey/B/inputs.json) · [原组与修订](before/journey/B/records.json) · [全程回执](before/journey/B/receipt.json)
- 修后　[练前回顾](after/journey/B/review-390.png) · [签发周报](after/journey/B/week/generated.png) · [同期](after/journey/B/week/aligned.png) · [签发月报](after/journey/B/month/generated.png) · [录完首组](after/journey/B/second.png) · [换重分支](after/journey/weight/review-390.png) · [结束](after/journey/B/finished.png) · [后续周报](after/journey/B/next/generated.png) · [周报原文](after/journey/B/week/download.md) · [月报原文](after/journey/B/month/download.md) · [练前原文](after/journey/B/reading.txt) · [后续周报原文](after/journey/B/next/report.md) · [合成输入](after/journey/B/inputs.json) · [原组与修订](after/journey/B/records.json) · [全程回执](after/journey/B/receipt.json) · [受影响](after/journey/affected/refreshed.png) · [无关对照](after/journey/unrelated/refreshed.png) · [受影响回执](after/journey/affected/receipt.json) · [无关回执](after/journey/unrelated/receipt.json) · [草稿与计划](after/journey/weight/receipt.json)

### C　从空库到第一次自由训练　·　已测范围通过

- 任务要求　运动导入至自由训练，RIR 未填、0、2 区分，订正保留发生时间。
- 修前核实　旧版可保留三组实绩和首组订正。纯运动总览、来源与空白训练重复入口需要修复。
- 原因与修复　贯通既有运动统计、导入批次、来源导航与自由记录，减少同功能入口。
- 现场实测　同库完成运动、重复、跳过、身体与两次同步，查心率换表后返回。搜索杠铃卧推，录 32.5、33.75、33.75 kg，首组由 8 改 10，末两组各 9，结束仍为三组。
- 正常对照　RIR 留空、0、2 保持有别。订正组 UUID 和发生时刻不变，原修订可追溯。
- 边界　日期由隔离的合成时钟提供。未测试真表同步。
- 主要代码　[overview.py](source/files/src/healthzip/ui/overview.py)、[body_workspace.py](source/files/src/healthzip/ui/body_workspace.py)、[settings_page.py](source/files/src/healthzip/ui/settings_page.py)、[workbench.js](source/files/src/healthzip/ui/strength_component/workbench.js)
- 修前　[导入后](nav/before/C/02-sports.png) · [本周运动](nav/before/C/03-workouts.png) · [点入心率](nav/before/C/09-heart.png) · [返回](nav/before/C/11-back.png) · [搜索别名](nav/before/C/query.png) · [三组实绩](nav/before/C/three.png) · [订正后](nav/before/C/corrected.png) · [训练结束](nav/before/C/finished.png) · [结束原文](nav/before/C/finished.txt) · [合成输入](nav/before/C/sports.zip) · [训练及导入回执](nav/before/C/receipt.json) · [批次](nav/before/C/results.json)
- 修后　[导入后](nav/after/C/02-sports.png) · [本周运动](nav/after/C/03-workouts.png) · [点入心率](nav/after/C/09-heart.png) · [返回](nav/after/C/11-back.png) · [搜索别名](nav/after/C/query.png) · [三组实绩](nav/after/C/three.png) · [订正后](nav/after/C/corrected.png) · [训练结束](nav/after/C/finished.png) · [结束原文](nav/after/C/finished.txt) · [合成输入](nav/after/C/sports.zip) · [训练及导入回执](nav/after/C/receipt.json) · [批次](nav/after/C/results.json)

### D　订正、解释与历史签发　·　已测范围通过

- 任务要求　解释过期拒用，历史重开保留原件，跨周 53 项回归。
- 修前核实　4.22 当时签发的 8 次在订正后仍可重开，作为需保留的正例。旧中止卡和心率选日存在缺口。
- 原因与修复　新冻结字段必须有独立版本和历史读取路径。历史只用原对象，新签发重新取截止前合格修订。
- 现场实测　11/25 上斜修订 2 的 8 次改为修订 3 的 7 次。旧周月和练前仍是 8，重签月报是 7。事实与受控解释分别签发、下载。迟到回答未覆盖锁定实绩。
- 正常对照　6 个旧版本各 3 份加 4.22 图形跟进共 19 份，53 项跨周跟进。原失败例可读可下载事实。
- 边界　真实模型请求为 0，不能推断模型质量。没有在旧客户端直接写新版库。
- 主要代码　[period_report.py](source/files/src/healthzip/workflows/period_report.py)、[report_catalog.py](source/files/src/healthzip/workflows/report_catalog.py)、[report_objects.py](source/files/src/healthzip/workflows/report_objects.py)、[session_review.py](source/files/src/healthzip/training/session_review.py)
- 修前　[订正前签发](before/visual/A/month/390.png) · [订正后重签](before/visual/A/corrected/corrected.png) · [旧签发原文](before/visual/A/month/download.md) · [重签原文](before/visual/A/corrected/download.md) · [合成输入](before/visual/A/inputs.json) · [修订前后](before/visual/A/revision.json) · [旧件重开](before/visual/A/month/receipt.json)
- 修后　[订正前签发](visual/A/month/390.png) · [订正后重签](visual/A/corrected/corrected.png) · [旧签发原文](visual/A/month/download.md) · [重签原文](visual/A/corrected/download.md) · [合成输入](visual/A/inputs.json) · [修订前后](visual/A/revision.json) · [旧件重开](visual/A/month/receipt.json) · [受控失败](generation/failure/390-failed.png) · [锁定后迟到](controlled/locked/result-390.png) · [周报事实版](explanation/week-390/pending.md) · [周报解释版](explanation/week-390/completed.md) · [月报事实版](explanation/month-390/pending.md) · [月报解释版](explanation/month-390/completed.md) · [跳周跟进原文](history/chain/fall_after_omit_no_intermediate_week/2026-12-19.md) · [历史核验](checks/logs/chain06)

## 真实视口与可达性

保持原 18 例的 14 份图形和 4 份文字身份。1440×900 行动及限制均保持 14/14。390×844 从 9 和 7 到 14 和 14，320×844 从 7 和 5 到 14 和 14。320×844、150% 字号从 0 和 0 到正文 10 和 4，此时允许纵向滚动，含内边距的元素为 10 和 2。使用 DOM Range 正文下沿和实际遮挡命中，不以标题或隐藏文字代替。

表中单位为 CSS 像素，每格为行动 / 限制。最后一列为大字正文露出所需的额外滚动距离。更多场景见 [固定分母、截图、宽高、文字分支及弹层](layout/index.html)。

| 场景 | 390 修前 | 390 修后 | 1440 修后 | 320 修后 | 320 大字 | 大字需滚动 |
|---|---|---|---|---|---|---|
| W10 | 572.98 / 622.92 | 305.11 / 355.05 | 344.14 / 396.33 | 348.7 / 421.67 | 663.55 / 840.61 | 0 / 0 |
| W02 | 689.42 / 739.36 | 282.39 / 332.33 | 318.25 / 370.44 | 355.14 / 405.08 | 595.39 / 737.91 | 0 / 0 |
| ordinary | 552.11 / 602.05 | 305.11 / 355.05 | 344.14 / 396.33 | 348.7 / 421.67 | 663.55 / 840.61 | 0 / 0 |
| no_rir | 574.83 / 624.77 | 327.83 / 377.77 | 344.14 / 396.33 | 348.7 / 421.67 | 697.62 / 874.69 | 0 / 30.69 |
| zero_rir | 574.83 / 624.77 | 327.83 / 377.77 | 344.14 / 396.33 | 348.7 / 421.67 | 697.62 / 874.69 | 0 / 30.69 |
| M06 | 1002.44 / 1075.41 | 386.14 / 459.11 | 406.72 / 458.91 | 438.02 / 510.98 | 906.64 / 1083.7 | 62.64 / 239.7 |
| load | 1071.78 / 1144.75 | 392.58 / 465.55 | 380.83 / 433.02 | 421.73 / 494.7 | 848.14 / 1025.2 | 4.14 / 181.2 |
| same_day_reversal | 707.7 / 780.67 | 350.55 / 423.52 | 370.03 / 422.22 | 350.55 / 423.52 | 765.78 / 942.84 | 0 / 98.84 |
| W06 | 979.55 / 1029.48 | 423.42 / 473.36 | 422.03 / 474.22 | 452.58 / 525.55 | 934.3 / 1111.36 | 90.3 / 267.36 |
| third_target_counterexample | 929.66 / 1002.62 | 415.5 / 488.47 | 396.14 / 448.33 | 436.38 / 509.34 | 840.09 / 1017.16 | 0 / 173.16 |
| duplicate_compound | 837.86 / 910.83 | 357.11 / 430.08 | 396.14 / 448.33 | 377.98 / 450.95 | 766.69 / 943.75 | 0 / 99.75 |
| pull_week | 824.72 / 874.66 | 392.58 / 442.52 | 380.83 / 433.02 | 413.45 / 486.42 | 838.48 / 1015.55 | 0 / 171.55 |
| pull_month | 954.73 / 1027.7 | 421.73 / 494.7 | 380.83 / 433.02 | 450.89 / 523.86 | 969.69 / 1146.75 | 125.69 / 302.75 |
| squat | 552.11 / 602.05 | 305.11 / 355.05 | 344.14 / 396.33 | 348.7 / 421.67 | 653.89 / 830.95 | 0 / 0 |
| dense | 1871.38 / 1944.34 | 489.89 / 562.86 | 458.5 / 510.69 | 541.77 / 614.73 | 1130.42 / 1307.48 | 286.42 / 463.48 |
| seven | 839.03 / 888.97 | 282.39 / 332.33 | 318.25 / 370.44 | 305.11 / 355.05 | 595.39 / 737.91 | 0 / 0 |
| equipment | 989.05 / 1062.02 | 450.89 / 523.86 | 417.52 / 469.7 | 480.05 / 553.02 | 1023.08 / 1200.14 | 179.08 / 356.14 |
| five | 992.44 / 1065.41 | 363.42 / 436.39 | 380.83 / 433.02 | 392.58 / 465.55 | 838.48 / 1015.55 | 0 / 171.55 |

其余 4 份文字为 W08、W09、body 与 zero_reps。另测 7 场、13 场 117 组、5 行、同名长器械。22 份均下载核对，126 次弹层返回焦点，713 行原组。颜色采用最终 SVG 及背景，见 [实际主题测量](nav/after/checks.json) 与 [问卷测量](train/contrast.json)。横竖切换、键盘、主题和草稿状态有回执，真机与软键盘未测。

## 回归、历史与重开性能

- 同一候选全量 pytest 收集、启动、结束均为 4456，通过 4456，失败、跳过、预期失败、意外通过、重复、漏跑、未完成均为 0。20 分片，前后代码一致。Node 20/20，两个 JS 语法检查、Ruff、git diff --check 均通过。专项 94、训练 96、导航 62 不与全量相加。[全量摘要](checks/full/summary.json) · [事件和分片](checks/full/collection/nodes.json) · [Node](checks/logs/node06)
- 主矩阵 27 组训练史各周月共 54 份服务签发。原 15 组共 30 份浏览器抽样。身体和密集补测 13 份中原 8 份浏览器路径全测。追加 7 份浏览器签发含其余 5 种输入、睡眠缺口加心率、SDNN 与 RMSSD 共存，独立计数。实际导出、错误数组、签发身份和账本由 [核验器](scripts/audit_delivery.py) 重查。
- [跨周 53/53](checks/logs/chain06) 包含跳周后末次 9 比上次 11 少 2、比最初 8 多 1。4.17 至 4.22 的 W02、ordinary、M01 共 18 份，另含 4.22 图形跟进。每份在候选独立副本读 31 次，并核对 390 和 1440 下载、原签发对象、工作区文字与账本。新签发身份不与异库的 ID 混比。
- 规模实测为 HiSilicon Kunpeng-920、192 个逻辑 CPU，Linux aarch64，临时内存文件系统。未清系统页缓存。全量结束后顺序测四组，使用过的机器仍有共享负载。热读为 30 次升序第 29 个值，计时包含历史入口点击到签发标识挂载并处于空闲。首次上限 3 秒，热 p95 上限 1 秒。服务生成只观测。四组实测均在要求内。

| 周期与库 | 工作组 | 首次生成 s | 首次重开 s | 热读 p95 s | 字节核对 | 结果 |
|---|---:|---:|---:|---:|---:|---|
| 周 · 多目标 | 213 | 24.632 | 1.530 | 0.362 | 31/31 | 通过 |
| 周 · 普通 | 16 | 10.095 | 1.087 | 0.489 | 31/31 | 通过 |
| 月 · 多目标 | 966 | 23.010 | 1.539 | 0.481 | 31/31 | 通过 |
| 月 · 普通 | 48 | 6.439 | 1.684 | 0.598 | 31/31 | 通过 |

多目标月报合计 966 组，其中 918 组已有目标归属、48 组未归属。918 行按首次展开生成，未将 48 组补入已有部位。图表大于 256 Ki 字符时使用 gzip 封装，浏览器在解压挂载后才发布图表签发标识。实测 4 组各 31 次，124 次身份和下载均通过。浏览器热 p95 按原始时间次序去掉首次，再取排序第 29 项。

最终外层并行命令会话退出码为 143，未能写出预期的收尾标记。各程序的独立退出记录共 24 项，均为 0（包含一次明细表驱动适配后的重跑）。性能脚本的独立日志和逐次回执均完整，另在独立目录用原四份合成库及全部回执再执行 verify.py，返回 0，汇总文件逐字节相同。见 [规模核验](scale/verify.log)、[独立复核](scale/independent-check.log) 和 [全量节点](checks/full/summary.json)。不依据外层进程状态推断子项通过。

## 失败、排查与重测

1. 首轮全量 4,409/4,430，有 21 处失败，包括临时树缺少 Git 元数据及解释、旧签发预期不一致。第二轮针对失败重测。早期 JS 通过语法检查但宿主 HTML 清理器误判比较符，真实页面未挂载，现有浏览器与嵌入测试双重检查。第三轮 4,448/4,453 的 5 项余力回归已修正。原始日志在 [排查目录](checks/interim/full03.json) 和 [布局记录](layout/README.md)。
2. A 原驱动把 6:45 的页面文本误判为缺失 405 分，改为同时核对弹层。早期 B 问卷提交时间落在模拟截止之后，旧状态被按规则读取。改为同时控制问卷和 SQLite 可见时刻，验证前后版本及动作实例。后续一次详情措辞断言误写，修正后同候选复跑。无真实按钮被强制点击。原重复中止跟进把“没有新完成组”写成没有新记录，增设失败测试及三条分支回归。
3. 第四轮 4,453 项全量通过，但多目标月报并发重开 1.493 秒。第五轮 4,454 项通过，独立热读 1.339 秒，超过预算。压缩大型冻结 JSON、按需生成逐组表格后仍有慢读。加入仅当前会话复用的一份已解码投影，要求库、引用、解码版本与重读对象全文全相等。签发元数据和 Markdown 仍每次从原件取。表格展开事件异步，最初立即数行失败，改为等表格实际可见，保留相同逐行校验。见 [旧版性能](checks/interim/scale05-results/summary.json) 和 [918 行及降级实测](layout/scale/README.md)。
4. 独立留出中，前序平板中止导致上斜此前实际完成组数变化，不应判 +2。保留首次失败，另加上斜排在首位的样本验证 +2。额外跨年测试发现同场重复动作误写换序并带入另一侧相邻引用，现明确重复实例、单侧标注和本行引用。实际删除睡眠初次指定错导出方命名空间，删除为 0。以同一导出方和 ID 重放后，原库 3/3→1/3，原件不变，见 [删除回执](after/removed-night/receipt.json)。导入删除时需使用导出方命名空间，设备显示名不能直接代替。
5. 其他驱动初始失败、临时服务退出、选择器调整及修前记录均单独保存，见 checks/interim、train/initial、train/logs、nav/initial 和 layout/initial。保留旧结果用于追溯，最终数字只用候选 06。已确认的测量边界包括 320 大字需纵向滚动，单侧 Markdown 摘要仍主要用条件编号，RMSSD 未在此月报单列，不支持浏览器原生解压时大型图表降级为正文与下载。未测 iPhone、Safari、WebKit、VoiceOver、真实软键盘、真人理解率、实际训练效果、真实模型或生产部署。

## 可复核的代码与交付

[65 个变更文件](source/changes.txt) · [本轮补丁](source/HealthZIP_4.23.patch) · [应用与反向验证](source/proof.json) · [交付核验脚本](scripts/audit_delivery.py)

- 基线摘要　`e8641516ca58cc0e266f345d6afd23d472f7fa4134b445168cf96094653c14e2`
- 最终候选摘要　`1235ac29b60ffa0247936e0e2852799f88d200115f301e6f1fd3316ea8ca1e9f`
- 补丁 SHA-256　`004ca9a1b160627e31cd44f7f77a6d8dc59394c57662b0eeee09d894a61ac94e`

基线 946、候选 952 个受测文件，忽略安装产生的 egg-info、字节码和缓存。逐文件比对临时副本应用与反向还原。交付目录另有完整变更后文件、合成输入、日志、下载与验收记录。归档不含 SQLite 库、私钥、外部许可索引或私人健康数据。
