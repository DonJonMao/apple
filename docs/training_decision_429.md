# 4.29 月报的原组、实绩与身体对照

[验收报告](../artifacts/decision_429/acceptance.md) · [四分化签发原文](../artifacts/decision_429/examples/split.md) · [最近一次反例](../artifacts/decision_429/examples/last_rebound.md)

## 同一份账本的三层读法

1. **记录层**使用本地 SQLite 的原训练事件、截止时刻可见的修订和日历窗口。月报、周报都保留明确目标和未归属的工作组。按动作看仅供本地阅读。只有具备该部位归属的事实进入对应部位分析。没有按动作名猜测目标，也没有把复合动作拆成刺激权重。
2. **实绩层**按动作和每场动作实例还原组位、负荷口径、实际次数或时长、组前实休和自报余力。记录任务可以跨负荷列出。判断同条件升降仍需同一物理序列、相同组位和连续的可比较记录。缺位、中止、换器械或换重会中断相应对照。计时以秒计，辅助档、每只、合计外重、自重和体重各有独立口径。单次新重量不建立同重趋势。
3. **解释层**从动作变化出发，保留严格配对、反例、未配对原因和执行条件。动作、日期、相邻两端的身体来源、修订、设备与协议必须支持跨动作解释。不能用多个组位重复同一晚扩大独立样本。若最新记录与原趋势相反，正文同时交代前期和最近一次。训练前发生、训练后才可见或确认的睡眠单列回看。截止后到达的记录不进入该份报告。SDNN、静息心率和自评保留各自单位与限制，不生成综合分或自动调重建议。

## 模块与字段

|环节|实现与核对方式|
|---|---|
|训练录入|[workbench.js](../src/healthzip/ui/strength_component/workbench.js) 和 [training_bridge.py](../src/healthzip/ui/training_bridge.py) 把开始和撤销送入原 edit_set 流程，带 set_uuid、实例、base_revision、event_id 与点击时间。原先一键完成仍可用。结束顺序有记录而组开始未知时，原始上下文用 prior_work_boundary=recorded_end 标记。严格的身体、前序量和跟进比较不使用它。|
|归属|[目标注册表](../src/healthzip/training/muscle_target_registry.json) 1.2.0 新增股四头肌群、腘绳肌群、小腿三头肌群、臀大肌及下肢与躯干稳定区域。T01 只支持术语。新条目带引入版本、独立生效时间及 explicit_training_goal_only。for_mapping 限制其用途。订正继续用独立的用户确认事件，不回写历史原组。|
|每组与分区|[muscle_judgment.py](../src/healthzip/analytics/muscle_judgment.py) 保留 ordinary。[report_reading.py](../src/healthzip/workflows/report_reading.py) 的 _scoped_tracks 按原组成员集合区分同一序列的不同归属。签发引用保持物理序列身份。|
|全身核对|[work_inventory.py](../src/healthzip/workflows/work_inventory.py) 用原组 UUID 集合对账，另核对实例、场次、值、单位与修订。图表行只算当期工作组，参考组和中止另列。缺少可绘制实绩时列 unplotted，给出原值、原因与修订。索引冲突停止签发。overview 提供去重合计、各类变化示例和证据入口。例子按类别取一项，所有动作保留在目录。|
|动作进展|[recorded_progress.py](../src/healthzip/workflows/recorded_progress.py) 生成逐次 rows 和原组 refs。[report_synthesis.py](../src/healthzip/workflows/report_synthesis.py) 绑定当月、周内和周报最近两场的不同窗口。训练中、训练后、练前三者不把上次事实自动确认成本次计划。|
|身体解释|[sleep_strength.py](../src/healthzip/analytics/sleep_strength.py) 保留可见性与睡眠身份。[month_body_review.py](../src/healthzip/workflows/month_body_review.py) 引用既有配对序号，单列回看、背景与其他睡眠，不新增严格配对。原始时间、来源、引用和修订可从图中查看。|
|读取|[report_graph.js](../src/healthzip/ui/report_graph.js) 只展示冻结的图表与原组。逐场实绩按需展开，保留日期和组位，关闭证据后焦点回到触发按钮。完整 Markdown 由同一签发摘要、记录与证据索引生成。|

## 历史、缓存与回退

新签发按 joint-period-report-4.29.0、calendar-multi-period-1.12、working-set-graph-7、observation-reading-14 和 report-reading-view-16 区分。无图时沿用适用的文本版本。肌肉判断事实更新至 1.11.0，睡眠原组方法 1.4，身体训练关联 1.3.0，练前阅读 11。未改日签发版本，未迁移数据库，未增加云端依赖。已有物理序列 ID 和旧签发原文保持冻结。用户更正或补入新资料后，重新签发才能在新快照看到变化。历史月报即使存在旧覆盖缺陷也不会被静默重算。

发生回归时先停用新签发入口，完整保留数据库、WAL 和内容对象，使用现有备份流程。对代码提交执行 git revert 并在隔离副本验证旧报告与旧版录入。保留 4.29 的只读程序或原始 Markdown 供已签发的 4.29 报告查阅。4.28 不保证识别新版目标和新版图表，不应直接用旧版覆盖生产库。需要恢复新版写入时先在副本重放校验。此次未部署，也未在用户数据上执行回退。
