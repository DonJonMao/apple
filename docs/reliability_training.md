# 训练记录的可靠性核查

基线 `4cfb698e`。对隔离库运行附件的 `run_probes.py`，按 `before/record/` 的五份 JSON 和 SQL 读取路径归责。下表的数字来自合成样本。不能据此判定真实历史被改过。

| 项 | 来源、身份与截止 | 决策代码及消费者 | 基线失败、失效与处置责任 |
|---|---|---|---|
| T01 | CSV/JSON 的来源名、组 UUID、源修订，导入时本机可知 | CLI、训练页 → exchange.import_training → _apply_source_revision → service._mutate → history_as_of | exchange.json 两格式均在值相等时跳过第 3 版，晚到第 2 版把 8 改为 6。导入事务须分开已见版本、已应用基线和待决冲突 |
| T02 | 同源场 UUID、场修订、动作实例及子组快照 | 同上 → delete_session、undo_event → 日历、导出及历史 | exchange.json 两格式 11 次本地编辑被隐去，删除 0、冲突 0，撤销仍 0 场。父场需单独登记、检查子项、区分场和组回执 |
| T03 | 详情补记的组 UUID、修订、实际结束与本机可知时间 | training_bridge._save_set、training_page → edit_set → 截止重放、周月报 | record.json 历史草稿用保存时间结算，11 月 0、12 月签发 1。事务校验执行区间，待补实际时刻时保留输入 |
| T04 | bootstrap 旧草稿、事件 ID、组版、所属实例与场状态 | REST、离线页 → offline.apply_event_batch、service.replay_outbox → add_set/edit_set | offline.json 结束场越界及删除场提交均 applied 重试亦同。锁内检查存续及场内时刻，合法晚到仍可入账 |
| T05 | 结束摘要请求 ID、父场版本及用户提交的反馈 | workbench.js → training_bridge._dispatch → end_session/update_session → 原场摘要 | record.json 两个请求均 saved，只有 6 分、1800 秒落库。按事件内容重放，冲突保留输入 |
| T06 | 删除确认场 UUID、父版及子项修订 | 工作台及离线批量 → delete_session → 日历、undo_event | record.json 看到 0 组后另一端完成 1 组，父版不变，旧确认隐藏实绩。锁内只复核该场，变化须重看 |
| T07 | 历史组 UUID、修订与条件，目标实例版本 | select_daily_history → workbench.js → _dispatch/_copy_values → add_set | record.json 每只 20 变合计 20，所见 20×8 实得 35×5，热身变工作。原组复核，含义变化须提示，落草稿 |
| T08 | 组 UUID、修订、争议及解决事件的记录时间 | _mutate、resolve_conflict → history_as_of、get_session_exercise → training_context.recording_context、建议 | conflict.json 争议时版本 32 未变，仍显示 +1，保留现值也不失效。冲突两端均需刷新，争议提案不作实绩 |
| T09 | 同场实际起止端点，独立手记和推算 | _rederive_session_rest → derive_rest 邻组事件 → 详情与截止重放 | rest.json 同起顺序 120/60，重叠 60，相接却 120。仅唯一相邻端点可推算，保留手记 55 与正常 60 |

正常训练修订经 `_invalidate` 推进训练版本、标记建议和分析过期。历史判断按事件时刻与本机 recorded_at 两道截止重放，冻结报告不回写。
