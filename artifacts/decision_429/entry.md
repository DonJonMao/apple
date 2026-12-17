# 练前与工作台验收 · 4.29

**第 4 组值得关注，录入仍从第 1 组开始。** 以 2026 年 11 月四场合成卧推和 12 月 5 日的练前回顾为例。上次末组做了 6 次，比今天明确选择的 8–12 次计划下限少 2 次。即使上次只点了“完成本组”，也可查到这组的手记实休 180 秒、前 3 组记录的 11、8、7 次和各组修订。缺少开始时刻时，26 次仅代表组序合计，无法证明第 4 组开始前已经做完这些次数。

[修前首屏](entry-recheck/before/plan_no_start-390/first.png) · [修后首屏](entry-recheck/after/plan_no_start-390/first.png) · [展开原组](entry-recheck/after/plan_no_start-390/evidence.png) · [实际录入位置](entry-recheck/after/plan_no_start-390/record.png) · [签发文字、原组引用与操作结果](entry-recheck/after/plan_no_start-390/result.json)

## 同一组实绩，三个历史入口

上海时间 11 月 3、10、17、24 日每场 60 kg。每组自报 RIR 2，从第 2 组起手记实休 180 秒。报告资料截至 12 月 2 日中午。此处的 `plan_no_start` 属于训练回放，每场四组。身体对照中的同名情景每场三组，分母分开。

| 日期 | 各组次数 | 记录合计 | 前 3 组记录合计 |
|---|---|---:|---:|
| 11/03 | 8 / 8 / 8 / 8 | 32 | 24 |
| 11/10 | 9 / 8 / 8 / 7 | 32 | 25 |
| 11/17 | 10 / 8 / 7 / 7 | 32 | 25 |
| 11/24 | 11 / 8 / 7 / 6 | 32 | 26 |

三个入口的修前、修后主图各覆盖 16/16 组。完整记录有 16 个开始时刻，另外两例均为 0。修前后两例的月报逐组报告升降，练前也未把上次第 4 组和本次计划连起来。新版同时呈现每场总数、前 3 组合计变化、首组 8→11 次与末组 8→6 次，保留余力及缺项。来源可按 `OUT/strength/<情景>/` 下的 `input.json`、`raw.json`、`summary.json`、`month.md`、`result.json` 依次核对。每个独立库内用原组 ID 与修订核对，跨库按合成输入核对。

下表的引文取自真实页面可见文字。引用数仅计“稍后看”或“上次关注”的第 4 组展开项，计数为单个视口内的原组数。修前的 0 表示该入口缺失，历史原组仍在库内。

| 历史入口 | 修前 | 修后 | 展开引用 | 桌面证据 |
|---|---|---|---:|---|
| `plan_full` 组起止完整 | “先核对今天的计划（8–12 次）。” | “先核对今天的计划（8–12 次），上次距本次下限差 2 次。”保留最近 7→7→6 次及对应三场日期 | 6→6 | [前](entry-recheck/before/plan_full-1440/first.png) · [后](entry-recheck/after/plan_full-1440/first.png) · [引用](entry-recheck/after/plan_full-1440/result.json) |
| `plan_no_start` 仅缺开始 | “核对顺序与此前做完的组，按新条件另记起点。” | “上次第 1 至 3 组记录合计 26 次。本组上次实际休息手记 180 秒。缺组开始时刻，组前完成量待核实。” | 0→4 | [前](entry-recheck/before/plan_no_start-1440/first.png) · [后](entry-recheck/after/plan_no_start-1440/first.png) · [引用](entry-recheck/after/plan_no_start-1440/result.json) |
| `plan_quick` 主行完成 | 同上，只提示另记起点 | “上次关注杠铃平板卧推第 4 组”“11/24 6 次”“本次计划 合计外重 60 kg × 8–12 次，上次距本次下限差 2 次。” | 0→4 | [前](entry-recheck/before/plan_quick-1440/first.png) · [后](entry-recheck/after/plan_quick-1440/first.png) · [引用](entry-recheck/after/plan_quick-1440/result.json) |

实际路径为“训练 → 继续训练 → 训练前回顾 → 展开第 4 组 → 返回 → 记录杠铃平板卧推第 1 组”。用 Enter 展开、Escape 收起，逐一核对 DOM 的 `sourceId`、`revision` 与本次签发的 `records`、`recorded_sets` 或 `preceding_sets`。完整历史显示 3 个末组及最近一场前 3 组，缺开始的两例只显示最近一场 4 个原组。记录按钮的目标 ID 和点击后实际获得焦点的输入框 ID 均指向本场首组，见 `first` 和 `record_landing`。

[完整历史手机首屏](entry-recheck/after/plan_full-390/first.png) · [快捷历史手机首屏](entry-recheck/after/plan_quick-390/first.png) · [快捷历史展开文字](entry-recheck/after/plan_quick-390/evidence.txt) · [缺开始时刻的展开文字](entry-recheck/after/plan_no_start-390/evidence.txt)

## 复制草稿后的七条跟进

每条路径从独立合成库复制 11 月 24 日的训练。同一复制事件送达两次仍只新增一场。四组草稿预填 11/8/7/6 次，完成状态、实际起止时间、实休和 RIR 均未继承。此处没有另选逐组计划，练前显示“杠铃平板卧推尚未选定工作组计划，先核对状态与安排，记录实际负荷和完成量，不为复测加组。”相关不适优先。

下列分支是对既有正确行为的回归。修前和修后同一分支的末组结论一致。除只做首组和不适分支，12 月 5 日前 3 组均为 11/8/7 次。训练后读取 11 月 30 日起的周报，资料截至 12 月 6 日 18 时。证据在 `OUT/strength/handoff.json` 的 `retest`，与任务包 `replay/evidence/handoff.json` 逐项对照。

| 分支 | 实际操作 | 实际结果 |
|---|---|---|
| `rise` | 起止完整，末组 6→8 次 | “这次回升削弱了继续下降的判断，单次变化不能确认恢复。” |
| `drop` | 只改末组为 5 次 | “本次继续减少，支持此前回落的观察。” |
| `partial` | 仅完成第 1 组 11 次 | “杠铃平板卧推第 4 组没有新记录，是否回升仍待观察。” |
| `no_start` | 仅新场缺开始，末组 6→8 次 | “记录值增加 2 次”“本次缺组开始时刻”，不更新原判断 |
| `quick` | 历史完整，本次主行直接完成 | 同样多 2 次，实休均为手记 180 秒。缺本次开始时刻，不更新原判断 |
| `usual` | 两场都用主行直接完成 | “两次都缺组开始时刻”，保留增加 2 次及实休，不更新原判断 |
| `pain` | 练前自报相关胸部不适，未开练 | “本动作暂停进阶。先处理当天状态，不为复测追次数。”无新周报 |

七条路径均用 `load_report` 重开原月报，与复制前保存的 Markdown 逐字节相同。六条有新实绩的路径也复核了新周报重开。未完成的组不补零。服务内部兼容状态 `observed_under_changed_conditions` 同时用于缺项情形，阅读时以实际缺项和能否更新判断为准。此处只验证保留签发正文，跨版本的证据哈希由历史兼容验收另行核对。

`handoff.json` 的 `weeks` 另含 11 月 23 日起的周报对照。按当周图点原组 ID 去重，`leg_plus_one` 为 10/10，`split` 为 33/33。入口脚本 `entry.py` 还连续两次导入仅含 4 条 Workout 的标准合成 Apple ZIP，返回 `completed`、`already_imported`。两轮均为 4 条运动、0 场逐组训练、0 工作组、0 导入错误，见 `OUT/strength/entry.json` 的 `watch`。运动场次本身不能提供各组次数。

## 从点击到保存

真实页面由 Streamlit 启动，Chromium 159.0.8154.6 访问本机服务。修前、修后均覆盖 390 × 844 触控模拟和 1440 × 900 桌面各三个模板情景，另在修后跑了一个手机动作选择流程。每次截图检查页面和工作台 iframe 的文档宽度，允许 1 CSS 像素取整误差。13 份回执未记录脚本错误或外部 HTTP 请求。截图表示当时视口，旁边的文本文件取自组件可见 DOM，包含可向下滚动的内容。

在 [修后录入页](entry-recheck/after/plan_no_start-390/record.png) 填入 60 kg、11 次、RIR 2。主行保留“完成本组”，增加可选的“开始本组”。以下时间来自合成时钟，已换算为上海时间。

| 手机操作 | 实际存储结果 |
|---|---|
| [触控开始](entry-recheck/after/plan_no_start-390/running.png) | 首组修订 2，进行中，开始于 17:10:04.973。次数和 RIR 仍在本地待提交 |
| 撤销开始 | 同一原组修订 3，回到草稿，开始时刻清空。已锁定的练前判断不回滚 |
| 模拟断网，触控开始 | 数据库未变。浏览器保存原命令 ID、实例、组、基础修订及 17:10:07.019 的点击时刻 |
| 恢复网络，整页刷新并重试 | 同一原组只增加一个修订至 4，开始时刻仍为 17:10:07.019。未提交的 11 次仍可见 |
| [完成并双击已完成按钮](entry-recheck/after/plan_no_start-390/completed.png) | 修订 5，结束于 17:10:17.533，11 次、RIR 2，原开始时刻保留。双击后数据库原组未变 |
| 第 2 组直接完成 | 另一原组修订 2，8 次，结束于 17:10:18.085，开始时刻为空 |

详见[操作原组和修订](entry-recheck/after/plan_no_start-390/result.json)中的 `offline_pending` 与 `recordings`。主行记录用户操作的时刻，无法独立证实身体动作的真实起止。休息计时器、上组结束时刻、计划休息和手记实休不会填入开始时刻。

## 自由训练目标与条件

[添加动作](entry-recheck/after/picker-390/select.png) → [补充本次条件](entry-recheck/after/picker-390/conditions.png) → [核对目标](entry-recheck/after/picker-390/added-0.png) → [刷新后文字](entry-recheck/after/picker-390/reopened.txt)。实际逐个选择后蹲的股四头肌群、罗马尼亚硬拉的臀大肌、腿弯举的腘绳肌群、站姿提踵的小腿三头肌群、平板支撑的躯干稳定区域。再添加未选目标的同名后蹲，第 6 项保持未指定。六次选择均检查写入的动作实例和卡片标题，刷新后重新读取六个实例，见[逐项结果](entry-recheck/after/picker-390/result.json)。

用户选择只表示训练目标。第一项单独确认“外部总重”后，器械实例仍未知，工作组仍为草稿。其余动作没有自动确认重量口径。这段浏览器流程检查选择与草稿保存，未将六个草稿当作已完成组。

## 缺陷与保护性测试

以下实现路径以 `src/healthzip/` 为起点。新增 Python 回归位于 `tests/integration/test_workbench_starts_429.py`，事件测试位于 `tests/training/strength_picker_events_check.cjs`。

| 复现现象与原因 | 修复位置及反例 |
|---|---|
| 旧主行只有完成命令，必须进详情才能填开始。旧版命令测试返回“未知训练操作” | `ui/strength_component/workbench.js`、`ui/training_bridge.py` 复用训练服务的事件与乐观修订。跨午夜、超级组错配、延迟、撤销、陈旧修订、更正由 `test_start_and_finish_capture_click_time_across_reconnect_midnight_and_corrections` 和 `test_start_cancellation_replay_and_concurrent_edit_never_replace_facts` 检查 |
| 严格比较缺乏起始时刻，练前也失去了可核查的末组记录，旧测试得到空的后组提示 | `training/session_review_reading.py` 的 `_recorded_plan_note` 从上次签发关注点核对原组、修订、负荷口径、器械及本次计划。缺开始时只给描述。阅读版本 10→11。见 `test_later_group_is_readable_without_promoting_missing_starts`。改为 70 kg 或申报相关不适后，`test_actual_limits_or_new_weight_take_priority_over_a_recorded_shortfall` 确认不再用上次与计划下限的差值提示训练者 |
| 新目标选择器初版把只含目标部位的动作当成已有逐组计划，导致“补充条件”消失 | `training/free_recording.py` 保留自由录入入口。见 `test_free_target_keeps_condition_controls_and_source_facts_separate`。明确沿用已确认条件时，上次不适、技术限制、次数、实休及 RIR 仍不传给新组 |
| 新选择器初版“回到已有动作”后，未提交目标会带进下次添加 | `workbench.js` 重新进入选择器即清空旧选择。Node 测试 `returning to an existing exercise discards the uncommitted target` 同时核对重新明确选择仍能提交 |
| 复制、同一请求重复提交、已有计划与实绩分离 | 沿用 `training/service.py` 的 `copy_session`。已有回归 `test_concurrent_delivery_of_same_command_creates_one_copy`、`test_planned_arrangements_are_remapped_without_making_effort_actual`、`test_copy_drafts_strip_effort_quality_times_and_reference` 继续通过 |

## 复跑与边界

在项目虚拟环境内运行。先按总验收说明把原始任务包回放至全新的 `OUT`。工作台驱动只读取该次回放的合成库，并通过 SQLite backup 在临时目录建立独立副本。浏览器需 Playwright 和 Chromium，必要时设置 `CHROME` 为本地可执行文件。

```bash
export PYTHONPATH="$PWD/src:$PWD:$PWD/tools:$PWD/tests/training"
export PYTHONDONTWRITEBYTECODE=1 STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
DEST="$(mktemp -d)"
python tools/decision_entry_browser_429.py "$OUT/strength" "$DEST"
pytest -q -p no:cacheprovider --tb=short tests/integration/test_{workbench_starts_429,training_bridge,session_copy*,monthly_inventory_429,pretraining_plan_427,pretraining_followup_428}.py tests/training/test_offline*.py
node --test tests/training/*check.cjs
node --check src/healthzip/ui/strength_component/workbench.js
ruff check src/healthzip/training/{session_review_reading,free_recording}.py src/healthzip/ui/training_bridge.py tests/integration/test_workbench_starts_429.py tools/decision_entry_browser_429.py
```

`DEST` 指向新的浏览器证据目录。修前在基线 3617e2f9 的独立检出根目录重设 `PYTHONPATH`，传入同一浏览器脚本的位置及基线自己生成的 `OUT/strength`，附加 `--before`。两轮输出分别位于 `DEST/before`、`DEST/after`。截图中的合成时刻、UUID 与复跑时可能不同。上述 Bash 专项 pytest 108 项、Node 24 项通过，0 失败、0 跳过，JS 语法及专项 Ruff 通过。专项与全量有重合。

**已验证**　七条跨月分支通过训练服务、工作台命令及签发服务重放。模板阅读、原组展开、当前录入落点、断网重试和选择器按上文范围在浏览器实测。下拉选值使用 Playwright 的选项选择接口。

**已实现待验证**　跨午夜、超级组、并发冲突和历史更正已在服务或命令层验证，本轮未逐项在手机浏览器操作。

**未完成**　本轮未做实体手机、Safari、真人训练理解度或真实设备时钟精度验证。七条分支未逐一进行浏览器端到端复跑。

**受阻**　本节合成回放与所列本机浏览器流程均无剩余阻塞。
