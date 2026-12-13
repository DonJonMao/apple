# 4.22 从上次的问题到今天第一组

先看[同一人三屏对照](../artifacts/decision_422/index.html)。下载后用浏览器打开本地 HTML 即可复查。开发基线为 feat/healthzip-monthly-v3 分支的 934172a2。

## 从图上查原组

- 周报默认比较最近两个可比工作组。切到上周同期，会显示各自的观察窗口、样本量和中位数。所选周只记录一场时，跨周变化不计作周内走势。睡眠标注它实际对应的两晚。
- 月报按场次排列。点任一列，日期、当场各组与对应身体记录一起切换。共用柱形的动作按各自次数读，原组仍独立。换序或换重先分段，多部位先选部位。点月代表值可查构成中位数的组。
- 练前先核对状态与计划。点本组按钮进入实际录入，查看后续关注项只读历史。明确完成当前组后才会推进。实记休息区分手记和秒表，与约定及由时刻推算的间隔分别保留。

## 可复算的判断

本周新增、最近相邻两场和旧问题起点分别保存。只有仍可用的原组及修订能更新旧问题。已在中间报告出现的记录仍约束后续判断。若旧比较不能更新，单列近期合格片段。签发前发生、签发后补录的实绩只计入相应训练期。看到实际休息与自报余力同时变化时会分别说明。没有足够依据就保留未知。

同组进阶必须同时满足证据、目标、状态、许可与真实计划变化。确认重新核验签发和当前实例。无变化、旧页失效或已锁定时保留原计划。跨组历史不会赋予写入权限。可选解释另行签发，不能改写本地事实、主入口或计划。历史沿签发时的版本读取。

## 修改入口

|范围|入口|
|---|---|
|跟进与执行条件|workflows 下的 observation_followup、observation_execution、observation_handoff、weekly_reading|
|报告事实与导出|analytics 下的 muscle_judgment、report_observations，workflows 下的 report_reading、report_graph、period_report、report_objects|
|进阶证据和写入|training 下的 option_scope、daily_history、review_option、state_scope，ai 下的 muscle_judgment|
|手机和桌面|ui 下的 theme、report_observations、report_graph、training_bridge、strength_component 及 assets|
|阅读版本|joint-period-report-4.22.0，calendar-multi-period-1.9，report-observations-8，observation-reading-8，report-reading-view-10，working-set-graph-1|
|事实与练前|muscle-judgment-facts-1.8.0，muscle-judgment-issuance-9，session-pretraining-review-1.9.0，pretraining-reading-5，daily-set-options-1.3.0，training-state-scope-2|

图表读取签发前生成的结构化投影。原组按标识去重，保存日期、实例、组位、修订、口径、配对与断点。精简阅读不需要重查当前训练。原文与逐句依据、原场次、完整轨迹和下载继续保留。外观选项只在界面会话中生效。

[验收记录](../artifacts/decision_422/acceptance.md) · [复现与回滚](../artifacts/decision_422/replay.md) · [修改文件](../artifacts/decision_422/files.md)
