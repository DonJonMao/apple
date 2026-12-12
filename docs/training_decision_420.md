# HealthZIP 4.20 · 读完周报，今天第一组怎么记

[离线前后对照](../artifacts/decision_420/index.html) · [逐项验收](../artifacts/decision_420/acceptance.md) · [重放方法](../artifacts/decision_420/replay.md) · [工作台操作](../artifacts/decision_420/flow/index.html)

基于 `feat/healthzip-monthly-v3` 的 `355e8f2f`，仅使用隔离的本地合成记录。已有周报和月报保持各自的签发内容。训练前先读本地事实，可选解释不会改变本场计划或代替本人确认。

## 从报告回到训练

1. 周报将本周、跨周和同条件下最近几场分开。最近两场都是 6 次时，先看之前是否做过 12 次。若做过，留意下一次能否回升，记录实际休息和执行情况。相同次数下余力减少或增加也会单独说明。
2. 月报保留较长的走势。例子中月中做过 12 次，此后 10、8 次。上斜换到夹胸之后时，原位置的 12 次单列，新位置从 9 次到 8 次。月报沿用既有判断，只更新共享事实与签发版本。
3. 训练前按本场动作实例、工作组位和计划修订匹配。普通次数才比较目标范围，单侧边界只解释已知一侧。只描述上次实绩和今天计划的关系。上限不构成额外进阶授权。换重、动作顺序改变、同名实例无法区分、单位不明或已有质量限制时保留核对提示。
4. 平板换重后按新条件记录。若上斜仍有同条件回落，查看入口可核对上斜原组，记录入口保留计划中的首组。已有草稿和本人手选仍优先。完成首组即锁定，未填组继续待观察。疲劳、不适及未确认状态优先处理。
5. 主睡眠显示本人同来源、同协议的可比晚数。完整性来自记录本身。来源明确报告不完整时才提示核对，单独确认某段睡眠不能说明整晚覆盖情况。单晚时长不用于解释上月实绩。

## 事实与边界

- `training/plan_comparison.py` 将本场组 UUID、修订和当前合格段的最近至多三条记录关联。早先不同负荷不参与次数差。每个值保留日期、原组、事件与修订。`training/session_review_reading.py` 协调状态、计划、复核动作和既有跟进，不写入实绩。
- `analytics/report_observations.py` 提供直接自报余力的共同检查。只在同次数尾段比较，缺数或区间不补点，0 有效。自报无法证明两次努力完全相同。`workflows/weekly_reading.py` 和 `workflows/report_reading.py` 冻结摘要及其引用。
- `workflows/longitudinal.py` 分开处理主睡眠覆盖、来源协议和本人参照。`training/review_binding.py` 比对旧签发时保留旧字段集合。`ui/strength_component/workbench.js` 将只读原组入口与本场录入目标分开。
- 本次使用 `joint-period-report-4.20.0`、`calendar-multi-period-1.7`、`report-observations-6`、`report-reading-view-8`、`observation-reading-6`、`muscle-judgment-facts-1.6.0`、`muscle-judgment-issuance-7`、`session-pretraining-review-1.7.0`、`pretraining-reading-3` 及身体上下文缓存 `body_context_v2`。历史轨迹身份仍使用原口径，不迁移或回写旧签发。

窄屏和大字号允许纵向滚动。缺少组开始时刻时，下一周报可能无法确认前序负担。详见[独立阅读评审](../artifacts/decision_420/review.md)。未进行真人、实体设备或真实模型验证。
