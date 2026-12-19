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

## 修后回放和对照

以下只用隔离生成的训练。沿用前表五个附件探针和同名 JSON。新增用例中，E 指 `tests/training/test_exchange_state.py`，R 指 `tests/integration/test_training_reliability.py`。期望值来自输入的先后顺序、已知原组和原始 SQL，重放器与产品界面均是被测对象。

| 项 | 实际回放 | 独立断言与正常输入 | 限制 |
|---|---|---|---|
| T01 | CSV 与 JSON 均依次观察到最高版 1、3、3，实绩始终 8 次 | E `revision_order_restart_and_retry` 按三份顺序全排列，交替格式、重复、重启，含正常接收 6 次。另测同版分支、待决、保留和采纳、决议前又改实绩 | 旧库没有登记过的源版本不能逆推。版本不明时请核对原始导出 |
| T02 | 本地 11 次保留，源删产生 1 个冲突，撤销后仍可见 1 场 | E `session_delete_restore_redelete_with_children` 核对无改动时整场删除、恢复各 1，组级计数 0。注入父场写失败后组与导入登记同时回滚。E `recomputed_neighbour` 覆盖 6 种顺序和有无独立编辑 | 动作条件或身份分歧需核对再导入，未自动拼接。诊断的版本差异仅列为复核线索，可能包括自动推算 |
| T03 | 旧草稿未填实际时刻时保留，无结束，12 月真实签发 0 组 | R `delayed_correction` 跨午夜场内晚到保存，补记前截止无记录，补记后 11 月 1 组、12 月 0 组。R `withdraw_actual_time` 允许已确认实绩撤回端点，拒绝场外替换 | 开场时仍可快速完成。已存在的历史场外值不擅自改写 |
| T04 | 离线越界、父场已删除均两次 failed，草稿未变，历史 0 组 | R `delayed_correction` 离线和工作台同一输入，场内晚到重送只写一次。真实离线断网刷新和首次回执丢失后保留两个相同值不同身份的真实组 | 拒绝后草稿待核，需提供场内真实时刻或先恢复父场 |
| T05 | 同基线新请求分别 saved、conflicted，首次仍为 6 分和 1800 秒。浏览器再核对、明确提交后为 9 分和 2700 秒，原结束不变 | R `end_receipt` 及 `reviewed_feedback` 校验同 ID 重放、改内容拒绝、补记仅写编辑字段、拒绝夹带放弃草稿。Node 检查核对前后表单与发送字段 | 需用户决定用哪份反馈，不自动覆盖。浏览器本机输入依赖可用存储 |
| T06 | 旧确认返回错误，实绩仍可见 1 组 | R `delete_confirmation` 验证新增、完成、编辑、恢复均需重看，其他场变化不阻挡。工作台、离线确认与撤销均验证 | 旧离线确认没有子项摘要须刷新。兼容保留低层服务在单次事务直接删除的调用方式 |
| T07 | 口径变化未确认及陈旧来源均未插入，正常热身复制及完成仍为热身。浏览器确认每只 20 kg 转为合计 40 kg | R `copy_binds_displayed` 覆盖同口径、类型、来源修订、器具数量、侧别、设备和整场。Node 检查源修订和手填路径 | 仅证据充分的已支持公斤口径可转换。缺更早显示版本的客户端需重开来源 |
| T08 | 实绩仍 13 次，争议时历史与工作台均标冲突，版本 32→33，增量 +1 暂停。保留已存后版本 34→35，恢复 +1 | R `competing_edit` 另测采纳提案后 7 次和疼痛才成为事实，仍不作确定比较 | 冲突提案保留在核对流程，已冻结报告不回写 |
| T09 | 并列两种写序和重叠都无推算值。端点相接为 0，正常 60，四类手记均 55 | R `interval_order_and_manual_rest` 以输入区间作预期，每类各 6 种写序。验证前组身份或明确无前组 | 端点缺失或无法唯一确定相邻组时仅保留可证实的手记与原因 |

修复后继续沿用户实际操作复测发现两处同根问题。结束冲突后旧按钮会继续发结束请求，真实 Chromium 320 下明确核对后仍为 6 分。现将后续操作单独绑定到已核对的反馈版本。在三组顺序全排列里，前组时刻更正让后组休息自动升版，6 种无本地编辑输入都误报冲突。现只认可逐级可证的 `derive_rest` 事件链，重测均可正常处理，插入一次人工编辑的 6 种输入仍需决议。决议时再次核对实际版本，避免旧提案吞掉后续改动。

## 复核与回退

- 在仓库根目录用隔离环境运行 `python -m pytest -q tests/training/test_exchange*.py tests/integration/test_training_reliability.py tests/integration/test_training_bridge.py` 和 `node --test tests/training/*.cjs`。原休息讨论夹具把固定历史组放在系统当前时刻的新场内，现明确同日场界，保留原始推算断言。旧并列端点测试改为断言不可唯一推算，继续验证索引变更前后一致。
- `python tools/recording_combinations.py OUTPUT --jobs 8` 通过 19 个两两组合与 96 个穷举输入。分别用 `tools/recording_reliability_browser.py` 和 `tools/recording_boundaries_browser.py` 测试 320、390、1440 宽，前者各测两种录入流程，后者核对口径、热身、补记、旧删除以及并发结束和补记反馈。每个脚本使用新的输出目录，后接 `--width` 指定单个宽度。独立离线流程运行 `python tests/training/offline_browser_check.py`。
- 本次训练修复沿用 `training_import_record` 等原表，未迁移重写原始组或已签发报告。来源名与组 UUID、场和动作的独立登记绑定，`raw_json.sync` 保存应用进度和决议。升级前以 SQLite 在线备份保留含已提交 WAL 内容的完整库。需回退时保留当前库及新导出，另用基线程序和升级前副本核查，不让旧程序接续写带新游标的库。升级后新增实绩和冲突需单独核对，不能指望恢复旧备份自动带回。
