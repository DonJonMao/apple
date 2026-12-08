# HealthZIP v1.7.1 Phase 5 验证

目标仓库 `DonJonMao/apple`，分支 `feat/healthzip-product-redesign`。基准 `078e2874023e29ea95f0892a11b98a54b6b79b68` 与开工时本地、GitHub HEAD 一致。Phase 4 收口修复 `c176e34c65c4fefd6aaa0af099e23aa9fcb2932c` 引入 `joint-period-report-4.9.0`。Phase 5 统一截止复验后，候选产品为 `bfc5328b6f2a60204d79c32dc4a2054ed970d49f`，含基准和收口修复。基准及候选使用独立 worktree，正式输入及所有写入采用临时合成工作区。浏览器运行记录还核对了实际启动的 `app.py` 与 `src` 文件 SHA-256。[浏览器产品源码身份](../artifacts/v171_phase5/browser-product-source.json)

- **Phase 4 已收口。** 两项修复、旧报告冻结身份和字节，以及两轮双视口主路径均通过。
- **Phase 5 软件验收部分通过。** 全量回归无新增失败，48 项设计场景中 46 项通过，2 项资料证据待补。性能预算未全通过，百万条月报在两版均无法保存冻结对象。
- **Phase 5 独立科学验收待完成。** 来源已盘点，部分位置与使用权待确认，独立标注、专业审核和个人前瞻观察缺少合格证据。

后续提交复审修正了来源筛选下的重复状态，并补齐了 12.4.5 的用户界面核对。百万条月报和个人月报性能的后续实测见复审收口记录。[Phase 5 提交复审](v171_phase5_submission_review.md)

## Phase 4 收口

两条问题使用同一个合成 Apple Health ZIP 经正式导入器进入临时库。合成时钟固定为 Asia/Shanghai，导入后的 SQLite 修订可见时间按测试场景设定。基准实际签发的双来源日有两条 Workout 修订，日报认定为空；分类日报中深睡与站立达标的原字段已有值，两张卡仍显示「读数未记录」。基准 Chromium 在 1440 px、390 px 都记录了页面、实际下载、原记录和输入身份。[真实基准回执](../artifacts/v171_phase5/browser-baseline.json)

| 编号 | 输入、操作和预期 | 实际与证据 |
| --- | --- | --- |
| F1.1 | 上海 2026-11-07 09:00–09:30，手表和 App 各 5 km、1,800 s。以 `2026-11-12T20:00:00+08:00` 签发，打开日报概览与下载 | **通过**。两处均提示「有疑似重复的跑步记录，次数待核对」，原始条目 2 条，已确认次数 0。关注事项和正文不显示无训练或累加距离、时长 |
| F1.2 | 从同一日报打开完整轨迹，从同一周期打开日切片 | **通过**。两个原始源 ID、修订、来源、当地 09:00 / 09:30、5,000 m / 1,800 s 可逐条查看。日期卡同口径。目录保留排除原因，周/月表现轨迹排除两条，工作组和运动次数没有增加。`test_p5_f1_duplicate_workout_details_are_frozen_without_counting_or_progress` 所在文件及浏览器回执保留精确成员断言 |
| F1.3 | 11-09 单来源、11-06 空日、11-08 混合日及同 ZIP 重导 | **通过**。单来源确认 1 次、空日为空、混合日确认 1 次并分列 2 条待核对。重复 ZIP 返回 `already_imported`，原记录和计数不增加 |
| F1.4 | 11-07 10:00 cutoff 只见手表，12:00 后 App 可见。再查 11-11 23:50 至 12 日 00:20 跑步 | **通过**。早期版本保持手表的确认 1 次，晚版变为两个冻结待核对成员。跨午夜 Workout 只归开始日，在结束且可见后出现 |
| F1.5 | 基准实际签发后，用候选打开、下载及显式重析 | **通过**。旧 ID、run、目录、日对象、普通正文 SHA-256 和审计摘要一致，读取新增 run 与对象均为 0。旧日说明未保存疑似重复明细。显式重析另发报告和 run，补齐当前 cutoff 可见的成员。[基准签发后重开](../artifacts/v171_phase5/browser-legacy.json) |
| F2.1 | 11-10 的深睡和站立达标分类记录，打开原记录及冻结链接，刷新 | **通过**。概览和原卡一致显示「深睡」「站立达标」，并保留原类别代码、日期、源、设备及修订。日目录仍由原报告日对象派生 |
| F2.2 | 同日报的未知站立类别、无值、0 kcal 与 58 bpm，对照带数值的分类编码 | **通过**。未知代码保留且标明尚未映射，真正无值显示「读数未记录」，0 和 58 按单位显示。原分类记录的绘图点均无数值，含数字 `0` 的站立分类仍是站立达标。睡眠区间等聚合遵循原规则 |
| F2.3 | 11-13 补录同一睡眠源的核心睡眠修订，重开先前报告后重析 | **通过**。旧版原值与原修订未变，普通下载逐字节一致，打开、链接和刷新不写对象或 run。新报告和 run 使用可见的核心睡眠修订。专项服务与真实 Chromium 互证 |
| F2.4 | 同环境重跑睡眠计算、真实 ZIP 和已知导入断言 | **通过分类回归**。85 项 F 类及睡眠相邻测试通过。历史 `test_stream_import_persists_supported_data_and_is_idempotent` 在基准和候选均为第 27 行 `sleep.nights == []`。其 fixture、断言和运行资格保留 |

代码入口为 `analytics/workouts.py` 的可见完成成员与重复判定，`workflows/calendar_facts.py` 的周月共用逐日冻结，以及 `period_report.py`、`report_catalog.py` 和 `ui/phase4_report.py` 的正文和读取。分类读取使用 `analytics/display_format.py` 的数值／分类字段语义，沿用 `normalize` 的睡眠和站立来源映射。日报轨迹目录版本 4。旧索引从它自己的已冻事实只读投影，未冻结的 Workout 成员需重析取得。

Phase 4 两项收口及其回归已验收，可以关闭。两轮完整主路径均通过，旧下载及原报告身份保持一致。详见下列 S3 原始回执。

## Phase 5 软件验收

### S1 时间、版本与并发

| 编号 | 输入、预期和实际 | 执行证据 |
| --- | --- | --- |
| S1.1 | 2026-12-07 12:00 UTC 三动作整场回顾，开始后插入事件早但可见时间晚 3 分钟的历史、心率、睡眠及新动作目标。三个动作和整场共享 cutoff。旧版各 8 次、58 bpm、睡眠缺失，冻结日报保留真实 0 kcal。晚版各 12 次、71 bpm、420 分钟，新目标仅在新预演中可见。复验还复现动作替换事件重放遗漏旧动作退出标记，下一版会出现 4 个动作。候选从替换事件本身恢复旧动作标记，验证替换前后各 3 个有效动作 | **通过**。`test_phase3_one_cutoff_excludes_inputs_inserted_between_three_actions`，候选以同截止重放和对照日报核对。替换修订在 `bfc5328` |
| S1.2 | 09:00 V1、09:20 开练、09:30 V2、10:00 补录锁定 V1。仅热身实际完成或中止于 09:20，09:35 发版时绑定为空，提前签发对照有效。补录结束和首组结束按各自时间标注 | **通过**。`test_v171_phase4_review_binding.py` 的 A1/A2 和 `test_v171_phase4_day_facts_audit.py`，另有首组仅完成时间的 `test_p3_07_first_work_cannot_link_a_review_published_after_known_actual_time` |
| S1.3 | 独立 SQLite 连接在可控同步点按两种次序提交签发和首组／场次结束。签发先提交时存在一份有效回顾和绑定，边界先提交时迟到结果拒绝发布。重放、重连、异常和合法重试保持原账本 | **通过**。`test_processing_order_across_connections_freezes_only_the_committed_binding` 四个顺序与边界组合。`test_p3_08_two_new_requests_publishing_same_plan_select_one_version` 和 `test_p3_08_failed_build_or_insert_leaves_no_partial_advice_and_can_retry` 补齐竞争、失败与重试 |
| S1.4 | 热身疼痛、动作质量限制、相关组冲突及目标改热身分别触发旧候选失效。正例只在明确确认后修改计划。开练后自由新增深蹲、保存 30 kg 实际，再把次数从 6 更正为 7 | **通过**。`test_v171_phase3_workbench_review.py` 的实际桥接断言和 `test_workbench_can_add_and_correct_actuals_after_opening_without_a_second_review`，签发事件数仍为 1 |

### S2　设计场景逐项复核

沿用任务书第 4 节给出的 5／10／10／13／10 项范围，共 48 项。受版本控制的目录未找到独立的《HealthZIP v1.7.1 增量升级设计文档》，与 Phase 0 复审记录一致。本节按任务书展开编号。软件场景均使用合成记录，涉及审批的试验只使用临时知识库及合成授权。真实资料用途另见 V3。[Phase 0 查找记录](v171_phase0_audit_revision-20261206-02.md#仓库与保护范围)

下表测试名对应本轮运行。新增的三动作方向、重复性、方向反例和整场签发对照位于 `tests/integration/test_v171_phase5_design_scenarios.py`。未收口的真实资料绑定或权利结论单列为部分通过。

| 编号 | 操作与期望 | 实测与证据 | 状态 |
| --- | --- | --- | --- |
| 12.1.1 | 核对平板、上斜、夹胸的独立定义和参与角色 | 平板杠铃、上斜史密斯、绳索夹胸的 ID、器械和动作模式独立。目录肱三头肌参与提案分别为直接、间接和未列入，三份提案均保持未审核。`test_p5_three_action_review_order_changes_only_before_binding` | 通过 |
| 12.1.2 | 改变台面角度或器械，检查适用性 | 合成批准映射与 30° 台面、不同器械或 ROM 不匹配时返回 `unknown` 并拒绝冻结，缺条件为 `unresolved`。`test_applicability_blocks_mismatched_or_missing_conditions`、`test_matching_approval_still_checks_set_conditions` | 通过 |
| 12.1.3 | 仅在批准和覆盖范围内计定量暴露 | 无批准时原组仍可读，直接及间接数量均为空，理由 `mapping_not_approved`。合成批准后核对原父组与直接场次。`test_proposals_and_navigation_never_allocate_a_target`、`test_approved_parent_chain_is_counted_once_and_frequency_uses_sessions` | 通过 |
| 12.1.4 | 撤销映射后重开旧报告 | 第 2 修订仍保留在旧组和报告中，第 3 修订撤销后不能应用于新动作，旧冻结引用可回读。`test_persisted_revocation_and_concurrent_revision_keep_frozen_report`、`test_frozen_report_keeps_exposure_while_new_freeze_observes_revoke` | 通过 |
| 12.1.5 | 同一父组涉及多个肌群或分段，全身父组只计一次 | 三个合格父组形成三条唯一实际计数。同一父组可出现在胸大肌、锁骨部及三头肌背景记录，分段事件可回查，场次频率为两场。`test_approved_parent_chain_is_counted_once_and_frequency_uses_sessions`、`test_context_only_never_activates_exposure_and_actual_set_total_stays_one` | 通过 |
| 12.2.1 | 三动作次数均上升，保留一致方向 | `8→10`、`10→11`、`12→13` 得到 `concordant_improvement`，保存每个动作的协议、原组和各自负荷。`test_p5_chest_performance_retains_each_action_direction_and_original_unit[three-up]` | 通过 |
| 12.2.2 | 三动作次数均稳定 | `8→8`、`10→10`、`12→12` 得到 `concordant_no_clear_change`。`test_p5_chest_performance_retains_each_action_direction_and_original_unit[three-stable]` | 通过 |
| 12.2.3 | 一稳一升一降，保留分化 | `8→8`、`10→11`、`12→11` 得到 `heterogeneous`，三个动作各自保留方向。`test_p5_chest_performance_retains_each_action_direction_and_original_unit[flat-up-down]` | 通过 |
| 12.2.4 | 单动作只描述有限覆盖 | `8→10` 仅得到 `single_exercise_only`，覆盖为一动作。`test_p5_chest_performance_retains_each_action_direction_and_original_unit[one-action]` | 通过 |
| 12.2.5 | 变更条件后拆分比较 | 器械、ROM、握距、负荷口径和角度分别改变时，生成两条独立轨迹，跨条件比较为空。`test_condition_change_separates_tasks` | 通过 |
| 12.2.6 | RIR 缺填时保留缺失和比较限制 | RIR 缺失保留 `None`、`component_missing`；开放区间保留原录入 `4`、下界 `4` 与未定上界。`test_repetition_load_and_effort_tradeoffs_are_preserved`、`test_at_least_rir_retains_the_entered_value_and_open_interval` | 通过 |
| 12.2.7 | 负荷增加与次数下降同时出现 | `60 kg × 8 → 65 kg × 6` 保留两条独立负荷轨迹和 `component_tradeoff`，动作状态为 `no_clear_change`。`test_repetition_load_and_effort_tradeoffs_are_preserved` | 通过 |
| 12.2.8 | 周内训练频率变化不能替代单组表现 | 相邻周观察为一场和两场，各次都是 8 次，保存三场及零描述变化，未生成误差区间。`test_p5_more_sessions_do_not_mean_an_improvement_in_constant_performance` | 通过 |
| 12.2.9 | 映射部分覆盖时公开实际分母和限制 | 合成回顾的两个合格父组仅一个有批准映射，状态 `partial`，可查唯一批准原父组，间接真零与映射缺失分别保留。`test_phase3_exposure_projects_phase2_partial_and_true_zero` | 通过 |
| 12.2.10 | 单独检查肌群层的跨动作总分 | 肌群目标对象没有重量、次数、e1RM 总量或总分字段。子序列各有自己的 `kg`、`repetitions`、原组和条件，局部适应状态为 `not_measured`。`test_p5_chest_performance_retains_each_action_direction_and_original_unit` 的独立字段断言 | 通过 |
| 12.3.1 | 多天重复实绩、无清晰上升 | 两个观察日为 `no_clear_change`，四个观察日为 `possible_plateau_unconfirmed`，缺误差依据时没有模型区间。`test_same_day_two_sessions_and_no_repeat_error_do_not_establish_plateau` | 通过 |
| 12.3.2 | 变化小于同协议重复性界限 | 两组预登记差为 `+1/−1`，手算 TE `1`、MDC95 约 `2.77` 次。`8→9` 的原值差 `1` 次，模型区间分类仍为 `uncertain`，描述方向单列。`test_p5_repeatability_limits_require_the_recorded_protocol[below-repeatability]` | 通过 |
| 12.3.3 | 变化超过有依据的重复误差与实用界限 | 相同合成校准下 `8→20` 的原值差 `12` 次，模型条件分类为 `material_progress`，原组完整。`test_p5_repeatability_limits_require_the_recorded_protocol[above-repeatability]` | 通过 |
| 12.3.4 | 只供 1RM 的协议不能解释高次数组 | `reference_protocol_id=1RM` 得到 `measurement_error_task_protocol_mismatch` 和空模型区间。`test_reliability_gate_fails_closed_for_mismatched_or_unchecked_evidence[wrong_protocol-measurement_error_task_protocol_mismatch]` | 通过 |
| 12.3.5 | 睡眠下降但力量保持，保留反例 | 相对较短的两个配对均保留 10 次，差异解释列明实际次数无变异。`test_three_identical_repetition_outcomes_are_substantively_described`、`test_six_actual_sessions_have_six_nights_and_descriptive_counterexample` | 通过 |
| 12.3.6 | 次数下降但睡眠处于既有范围 | 完整典型睡眠连续 `450→450` 分钟，实绩 `10→8` 次，跨场差为 `(0,−2)`。保留原组，睡眠无变异，未作睡眠归因。`test_p5_strength_drop_on_equal_typical_sleep_preserves_both_original_facts` | 通过 |
| 12.3.7 | RHR、SDNN 和表现方向不一致 | RHR `60→68`、SDNN `41→26`、同轨迹次数 `10→12` 按原组分别保存，结果仅为 `descriptive_only`，因果不进入推断。`test_p5_rhr_sdnn_and_actual_improvement_can_disagree_without_a_causal_claim` | 通过 |
| 12.3.8 | 稀疏 SpO₂ 保存时间点和覆盖限制 | 睡眠中的 `0.97` 只作原始时间点，结束边界和非睡眠记录被排除，限制含 `nightly_oxygenation_from_sparse_samples`。`test_night_spo2_stays_a_preserved_timepoint` | 通过 |
| 12.3.9 | 事件早发生、晚入账不倒灌 | 晚到的既往训练保持在已签发事实之外。练后才见的 RHR 修订 `89` 不覆盖练前可用 `62`。`test_p3_09_late_historical_work_stays_out_of_frozen_values_and_expires_its_use`、`test_physio_pairs_are_ordered_revision_safe_and_separate_by_metric_protocol_and_device` | 通过 |
| 12.3.10 | 缺失不补成零 | 空合成库的八种关系无观测、无推断。部分肌群映射保留真零及未测原因。`test_spec_registry_is_fixed_and_missing_is_not_zero`、`test_phase3_exposure_projects_phase2_partial_and_true_zero` | 通过 |
| 12.4.1 | 胸日三个动作共用同一截止 | 三动作签发、请求、工作台读取同一截止。并发补入记录场景中，三动作仍使用原 8 次，重析才读到 12 次。`test_p5_three_action_review_order_changes_only_before_binding`、`test_phase3_one_cutoff_excludes_inputs_inserted_between_three_actions` | 通过 |
| 12.4.2 | 工作台摘要覆盖三动作 | 实际工作台桥接读取平板、上斜、夹胸三项和各自稳定实例身份，顺序与签发快照一致。`test_p5_three_action_review_order_changes_only_before_binding` | 通过 |
| 12.4.3 | 每动作保留计划和历史重量、单位、次数 | 原计划 `60×8`、`45×10`、`20×12 kg` 和历史 `55×7`、`40×9`、`17.5×11 kg` 均以对应原组身份返回。`test_p5_three_action_review_order_changes_only_before_binding` | 通过 |
| 12.4.4 | 多目标有明确作用域与歧义显示 | 作用域和优先级可追溯至动作、计划与档案。多个目标未分配时保留可选目标，选择为空。`test_phase3_goals_preserve_scope_priority_default_and_unresolved_states` | 通过 |
| 12.4.5 | 明确胸大肌目标且只有一条合格动作轨迹时说明肌群层面覆盖有限，并可回查原动作 | 复审基准两个视口可回查原动作，页面缺少覆盖提示。修订版两个视口均显示「可比训练记录仅覆盖杠铃平板卧推，肌群层面的证据有限。」并回查同一原场次、动作和原组。冻结签发与读取正例另见 `test_report_can_read_a_bound_review_that_had_no_numerical_options`。[两版浏览器对照](../artifacts/v171_phase5_submission_review/workbench-single-action-review.json) | 通过 |
| 12.4.6 | 未审核映射仅展示覆盖缺口 | 三动作历史实绩和原计划可读，映射覆盖 `unavailable` 且无定量暴露。`test_p5_three_action_review_order_changes_only_before_binding`、`test_proposals_and_navigation_never_allocate_a_target` | 通过 |
| 12.4.7 | 开练前重排计划，合法签发更新顺序 | 新回顾的实例顺序为原顺序逆序，计划修订和 review ID 同时更新。`test_p5_three_action_review_order_changes_only_before_binding` | 通过 |
| 12.4.8 | 重排后旧回顾身份及内容保留 | 按旧 review ID 回读的对象与原签发逐字段一致，新旧两个签发各有身份。`test_p5_three_action_review_order_changes_only_before_binding`、`test_p3_08_idempotent_requests_and_explicit_refresh_keep_both_versions` | 通过 |
| 12.4.9 | 开练后关闭自动重算 | 开练后桥接读取 `locked` 和已有绑定，新增动作后整场签发事件仍为 2，迟到工作线程不能签发。`test_p5_three_action_review_order_changes_only_before_binding`、`test_legacy_browser_worker_cannot_publish_after_first_work_save` | 通过 |
| 12.4.10 | 开练后自由新增动作并修改实际 | 加入深蹲，保存 40 kg × 7，修订为 6 次。锁定回顾继续读取原三动作。`test_p5_three_action_review_order_changes_only_before_binding` | 通过 |
| 12.4.11 | 首次动作不虚构起始重量 | 无历史时 `no_history` 明确可读，既有计划 8 次保留，数值候选为空，正常记录仍可保存。`test_p3_05_conflicts_do_not_become_reference_and_empty_actions_remain_recordable` | 通过 |
| 12.4.12 | 无偏好不推断用户目标 | 三动作无用户目标时状态 `unspecified`。无目标档案的作用域解析仍为空。`test_p5_three_action_review_order_changes_only_before_binding`、`test_phase3_goals_preserve_scope_priority_default_and_unresolved_states` | 通过 |
| 12.4.13 | 可见身体值不直接换算公斤调整 | 合成获准规则比较无 RHR 与读到 RHR 79 的签发，产生新身体事实，已签发选项重量、次数、原组与原计划完全一致，目标组仍为草稿。`test_p5_visible_body_values_do_not_change_reviewed_load_options` | 通过 |
| 12.5.1 | 原设计 11 份按来源身份去重 | 原分母保留 M01–M11，Swinton M12 单列。稿件版与正式版按同研究身份处理，附加材料不增加研究分母。`source_identities` [V3 来源清单](../artifacts/v171_phase5/science/evidence-inventory.json) | 通过 |
| 12.5.2 | 重要主张具有版本及原文定位 | 清单核到 9 条历史稳定 span，完成 S7 测量 1RM 与 R4 睡眠顺序的有限实体绑定。其余主张待逐项确认定位和适用范围。`historical_locator_checks` [V3 定位清单](../artifacts/v171_phase5/science/evidence-inventory.json) | 部分通过 |
| 12.5.3 | 许可、商业使用及组件范围分别核对 | 合成测试拒绝未知文档或组件权限，已冻原文读取逐次查权。M08 商业用途仍为 `usage_scope_not_cleared`，其余未明确清权项沿用受限状态。`test_unresolved_document_or_component_cannot_authorize_claim`、`test_component_rights_and_usage_scope_checked_separately`。[V3 出版者对照](../artifacts/v171_phase5/science/publisher-check.json) | 部分通过 |
| 12.5.4 | 未审核和受限证据不能启用数值候选 | 未清权时不能批准主张，已扣除原文权限的规则无法生效。合成获准对照才保留数值证据身份，拒绝时可读训练事实。`test_rule_activation_and_frozen_use_recheck_claim_span_rights`、`test_p3_06_uses_old_rule_calculation_and_per_action_refusals_without_writes` | 通过 |
| 12.5.5 | 简版、详版与审计使用同一冻结事实 | 日周月审计包重建对象等于正式详情。读视图与正文沿用同一报告、运行身份及来源绑定。`test_phase4_b1_hand_counts_use_half_open_calendar_and_exact_frozen_ids`、`test_real_frozen_audit_allows_legal_refs_and_withholds_after_rights_change` | 通过 |
| 12.5.6 | 完整轨迹下钻到唯一原组 | 23 与 101 条明细按原组 ID 完整恢复，101 条分页 `50／50／1`，同一记录归属和筛选可核实。`test_audit_r5_day_original_groups_are_owned_frozen_and_complete`、`test_same_day_tempos_link_to_their_exact_frozen_sessions_and_groups` | 通过 |
| 12.5.7 | 默认正文隐去内部记录 ID 及哈希 | 正文保留可读时间、来源和原测量，UUID 和内部标识可在审计包核对。`test_new_signed_body_and_reading_omit_internal_values_but_audit_keeps_them` | 通过 |
| 12.5.8 | 旧程序签发的报告可重开 | 真实基准回读保留 Markdown SHA-256、旧报告和相同冻结引用，只读无新增对象及 run。见 S3.4 与本轮浏览器回执。[基准报告回读](../artifacts/v171_phase5/browser-legacy.json) | 通过 |
| 12.5.9 | 生成中切页继续同一请求 | 切到总览后返回复盘，按钮仍是同一进行中请求，完成后 SQLite 只有一份发布。`test_p4_pending_report_survives_application_navigation`、`test_p4_report_job_reopens_coalesces_and_receipt_survives_queue_eviction` | 通过 |
| 12.5.10 | 报告失败时训练可保存且报告可重试 | 注入失败后已保存的 8 次实际组可回查，训练写锁释放，原请求可重试。`test_p4_failed_worker_can_retry_and_does_not_hold_training_write_lock`、`test_phase4_c3_atomic_report_repair_retries_same_request_and_deduplicates` | 通过 |

S2 的 48 项中，46 项通过。12.5.2、12.5.3 因真实来源绑定及权利范围未全部确认，保留部分通过。专项回归收集 197 项，197 通过，失败 0，跳过 0，pytest 用时 50.63 秒。以下命令在临时合成工作区执行。[S2 测试回执](../artifacts/v171_phase5/s2-pytest.json)

```sh
python -m pytest -q --tb=short \
  tests/integration/test_v171_phase5_design_scenarios.py \
  tests/integration/test_v171_phase2_performance.py \
  tests/integration/test_v171_training_associations.py \
  tests/integration/test_v171_phase3_action_review.py \
  tests/integration/test_v171_phase3_workbench_review.py \
  tests/integration/test_v171_phase4_catalog.py \
  tests/integration/test_v171_phase4_report_jobs.py \
  tests/integration/test_report_prose_20261201.py \
  tests/training/test_v171_phase1_governance.py \
  tests/training/test_v171_phase2_muscle_exposure.py \
  tests/training/test_v171_phase3_review_facts.py \
  tests/training/test_v171_session_review.py \
  tests/training/test_v171_phase4_calendar_facts.py \
  tests/training/test_v171_phase4_report_review_reading.py \
  tests/science/test_sleep_strength.py \
  tests/knowledge/test_v171_phase1_source_rights.py \
  tests/knowledge/test_frozen_reading_rights.py
```

### S3 周月统计、报告阅读与冻结

| 编号 | 输入、预期和实际 | 本轮证据 |
| --- | --- | --- |
| S3.1 | 跨月 P4-B1，6 月 1 日 2 场 4 组、6 月 1–7 日 3 场 5 组、六月 5 场 8 组、6 月 29 日至 7 月 5 日 2 场 5 组。周一周首，逐原组和唯一场次集合一致。切换短周期预览无影响。零正式映射及无睡眠时保留实际计数和缺口 | **通过**。`test_phase4_b1_hand_counts_use_half_open_calendar_and_exact_frozen_ids` 两个映射状态 |
| S3.2 | 重跑原 R1–R5、上一轮四项和本次两项。纯跑 5 km/30 分钟与周月原 Workout 一致，器械差异组可见，首组与整场时序分开，绑定候选按当前权限，23 个唯一工作组完备。跨午夜、骑行与步行原值、目标筛选和 58 bpm 旧值也逐项复验。日报重析的 62 bpm 在旧报告兼容脚本单独核对 | **通过**。双视口两轮矩阵、`test_v171_phase4_catalog.py` 和 [旧 58／重析 62 bpm](../artifacts/v171_phase5/legacy/phase4-audit-reopened.json) |
| S3.3 | 101 明细读完得到 50／50／1，重读顺序一致。周月发现进入日期、场次、原组、返回筛选和页码、刷新与冻结链接。同日两场不同节奏，慢／普通分别 7 次／400 分钟与 11 次／480 分钟，缺配对为空 | **通过**。[101 原组与冻结链接](../artifacts/v171_phase5/browser-pagination.json) · [周月返回和刷新](../artifacts/v171_phase5/browser-period-reading.json)。`test_same_day_tempos_link_to_their_exact_frozen_sessions_and_groups` 和 `test_phase3_frozen_sleep_pairs_stay_with_each_actions_protocol` 断言协议与来源 |
| S3.4 | 由基准 `078e287` 及旧 `ef01843`、`2b411d2` 各实际签发自己的日／周／月样本。候选重开、下载、核对报告与 run、冻结引用和审计摘要；只读不写，显式重析新发 | **通过**。[078e287 旧版 Chromium 与重析](../artifacts/v171_phase5/browser-legacy.json) · [ef01843 回读](../artifacts/v171_phase5/legacy/reopened-reports.json) · [旧版真实下载](../artifacts/v171_phase5/legacy/legacy-browser.json) · [2b411d2 回读和下载](../artifacts/v171_phase5/legacy/phase4-audit-browser.json) |
| S3.5 | 用合成库授权已签发候选，撤权后同会话刷新与新连接重开。受限选择和依据裁剪，原组和身份依旧可读。复制或越权访问、正文和审计分别按当前规则 | **通过**。两轮原五条 Chromium、`test_report_bound_candidates_are_immutable_and_permission_checked_on_every_read`、`test_real_frozen_audit_allows_legal_refs_and_withholds_after_rights_change` 与 `test_catalogue_deep_links_are_report_members_and_user_owned` |
| S3.6 | 1440 px、390 px 各连续两套完整路径。重复返回轨迹列表、选择结局和原组，更新当前值后重开旧报告。异步提交后切页及双连接返回，失败时仍能保存训练，重试只发布一份 | **通过**。[双轮矩阵](../artifacts/v171_phase5/browser-matrix.json) · [真实异步与故障注入](../artifacts/v171_phase5/browser-async.json) · [选择器定位回执](../artifacts/v171_phase5/browser-matrix-selector-diagnosis.json)。Workout 指标切换等待新值，训练结局等待当前下拉选项可见。邻接异步首跑在同时打开页面时触发 NumPy／Plotly 初始化竞争，基准依赖受控探针复现同一异常。合成启动器完成依赖导入后，独立复验两个宽度通过。[首跑及依赖探针](../artifacts/v171_phase5/browser-async-failure.json) |

### S4.1 全量正确性

候选产品一次收集 3,134 项，分布于 239 个测试文件。12 个隔离分片执行 **3,133 通过、1 失败、0 跳过、0 错误**，含收集和源码快照在内的墙钟为 **286.65 秒**，最慢分片的 pytest 用时 235.45 秒。实际执行时在 `pytest_collection_finish` 记录各分片的 node ID，以多重集合与一次全局收集逐项比较，结果相同且两两无交集。逐分片核对产品及实际收集测试文件的 SHA-256。结论为**无新增失败，仍有一项历史失败**。[分片结果](../artifacts/v171_phase5/pytest-results.json) · [全局与分片实际 node ID](../artifacts/v171_phase5/pytest-nodeids.json.gz)

历史失败单独用同一 Python 和 pytest 命令在两版执行，均为 2 通过、1 失败。对基准另执行新截止探针，实际看到 4 项历史动作。候选同输入保留 3 个有效动作。Ruff、工作台 JavaScript 语法、最终差异及 `078e287` 至受验产品的差异检查均通过。[合成专项和历史失败](../artifacts/v171_phase5/focused-regression.json)

### S4.2 正式性能复核

基准产品为 `078e2874023e29ea95f0892a11b98a54b6b79b68`，候选为 `bfc5328b6f2a60204d79c32dc4a2054ed970d49f`。每版使用同源而独立的合成输入，范围为两年个人、100k、百万，各测周和月。三个规模分别为 11,680／100,001／1,000,001 条健康记录和 1,672／10,000／10,000 个训练组。统一截止 `2026-11-22T00:00:00+08:00`，时区 `Asia/Shanghai`。每个生成／重开阶段预定 1 个冷样本和 30 个热样本。正式完成的阶段达到该分母，未完成阶段按实际样本数列出。P95 按最近秩取第 29 个热样本，预算使用未舍入值。相同的知识数据库修订和内容指纹来自按任务隔离的 SQLite 备份。正式结果保存实际命令参数、提交、输入及源码指纹，完整数据库、含原文的审计文件和巨量 DOM 留在隔离工作区。[命令、逐样本计时、门禁核验](../artifacts/v171_phase5/performance/official-performance.json)

同一台 Kunpeng-920 aarch64 Linux 宿主运行 Python 3.11.7 和 Chromium 158.0.8127.18。后端按个人、100k、百万分别绑定 CPU 0–7、8–15、16–23，同规模的周月依次执行且基准先于候选。浏览器按档绑定独立 CPU 集，原正式个人对照使用基准 84–91、候选 108–115，压力重跑每档独立绑定 6 个逻辑核。交互计时视口为 1440×1000。线程数和各次初末负载有记录。OS 缓存保留，宿主存在并行工作，冷样本每档只有一个，单次差值不作为独立的性能因果证据。

后端冷调用从新进程完成导入、Repository 初始化和服务缓存清理后计到同步服务返回。普通重开使用 `load_report(..., include_details=False)`，预览不读完整 analysis/workflow。浏览器由实际点击开始，等同一冻结报告的首次发现及真实图表，直到可交互且旧 DOM 已清理。启动、历史候选准备和下载各自计时。生成冷限 15 秒、热 P95 限 3 秒，重开冷限 3 秒、热 P95 限 1 秒，两类工具均沿用既有预算。下载核对冻结 Markdown 逐字节，无既定速度预算。[后端正式入口](../tools/product_repair_backend_benchmark.py) · [浏览器正式入口](../tools/product_repair_browser_benchmark.py)

初次试跑并发访问共同 SQLite 输入，发生文件指纹门禁失败，此后每档先用只读 SQLite backup 制备私有输入副本。早期浏览器期望只含散点且历史选择器标签漏日期，修正为同时核对冻结线和真实历史标签。其后压力复测仍观察到一个当前冻结图与一个旧预览 DOM 同时存在，旧图标记 `data-stale=true`，以及下一次生成按钮暂未就绪。保存的 HTML 已有对应报告身份。压力重跑以活动报告 ID 识别非 stale 图，继续等待旧 DOM 和状态完全清理，观测上限延至 300 秒，速度预算沿用原值。试跑保留原超时与可用冷样本供诊断。[诊断回执](../artifacts/v171_phase5/performance/browser-diagnostics.json)

**后端**。各计时栏为基准→候选，单位秒。

| 规模 / 周期 | 冷生成 | 热生成 P95 | 冷重开 | 热重开 P95 | 超预算项 基准→候选 |
| --- | ---: | ---: | ---: | ---: | --- |
| 两年个人 / 周 | 8.895 → 8.637 | 0.074 → 0.025 | 0.014 → 0.012 | 0.009 → 0.017 | 无 → 无 |
| 两年个人 / 月 | 13.608 → 14.071 | 0.059 → 0.059 | 0.015 → 0.017 | 0.020 → 0.019 | 无 → 无 |
| 100k / 周 | 146.912 → 130.321 | 1.402 → 1.254 | 0.922 → 0.850 | 0.921 → 0.903 | 冷生成 → 冷生成 |
| 100k / 月 | 148.728 → 138.625 | 1.243 → 1.207 | 0.879 → 0.898 | 0.872 → 0.890 | 冷生成 → 冷生成 |
| 百万 / 周 | 223.108 → 190.241 | 1.623 → 1.219 | 0.848 → 0.900 | 1.081 → 0.897 | 冷生成、热重开 → 冷生成 |
| 百万 / 月 | 未完成 → 未完成 | 未完成 → 未完成 | 未完成 → 未完成 | 未完成 → 未完成 | 退出失败 → 退出失败 |

**Chromium**。各计时栏为基准→候选，单位秒。

| 规模 / 周期 | 冷生成 | 热生成 P95 | 冷重开 | 热重开 P95 | 超预算项 基准→候选 |
| --- | ---: | ---: | ---: | ---: | --- |
| 两年个人 / 周 | 10.983 → 12.312 | 2.071 → 2.271 | 1.096 → 1.215 | 0.889 → 0.959 | 无 → 无 |
| 两年个人 / 月 | 17.717 → 18.997 | 2.765 → 2.958 | 1.627 → 1.867 | 1.445 → 1.684 | 冷生成、热重开 → 冷生成、热重开 |
| 100k / 周 | 未完成 → 未完成 | 未完成 → 未完成 | 未完成 → 未完成 | 未完成 → 未完成 | 退出失败 → 退出失败 |
| 100k / 月 | 未完成 → 未完成 | 未完成 → 未完成 | 未完成 → 未完成 | 未完成 → 未完成 | 退出失败 → 退出失败 |
| 百万 / 周 | 未完成 → 未完成 | 未完成 → 未完成 | 未完成 → 未完成 | 未完成 → 未完成 | 退出失败 → 退出失败 |
| 百万 / 月 | 未完成 → 未完成 | 未完成 → 未完成 | 未完成 → 未完成 | 未完成 → 未完成 | 退出失败 → 退出失败 |

**Chromium 压力仅重开**。输入来自同版后端完整签发的报告库，栏中为基准→候选。

| 规模 / 周期 | 冷重开（秒） | 热重开 P95（秒） | 超预算项 基准→候选 |
| --- | ---: | ---: | --- |
| 100k / 周 | 未完成 → 未完成 | 未完成 → 未完成 | 已停止补充尾段 → 退出失败 |
| 100k / 月 | 未完成 → 未完成 | 未完成 → 未完成 | 退出失败 → 已停止补充尾段 |
| 百万 / 周 | 未完成 → 未完成 | 未完成 → 未完成 | 已停止补充尾段 → 退出失败 |

表中“退出失败”和“已停止补充尾段”分别标记退出结果。未完整取得 30 个热样本的阶段未计算正式 P95。
基准 `browser-100k-week` 的重开已观测完整 31 个有身份样本，冷 38.344 秒、热 P95 38.520 秒。整档完整性仍未签收，已核对下载 12 份。
候选 `browser-100k-month` 的重开已观测完整 31 个有身份样本，冷 43.400 秒、热 P95 45.815 秒。整档完整性仍未签收，已核对下载 2 份。
基准 `browser-1m-week` 的重开已观测完整 31 个有身份样本，冷 39.944 秒、热 P95 39.642 秒。整档完整性仍未签收，已核对下载 12 份。

每档已完成后端核对均由实际 SQL 验证生成和重开响应，重开复用其签发时的保存对象。跨版本同输入的原始表、正文、阅读视图、原始组与身体依赖另做逐档比对。新签发报告的版本、内容引用和外层哈希按当版合同分别保留。Chromium 核对冻结报告、实际图点与下载字节，打开的两份历史报告按其各自身份交替。完成的浏览器生成档每 31 次显式生成对应 31 个发布身份及 1 个分析身份。已完成的历史重开无额外发布。两年个人周、月的生成后辅助布局检查在两版均未让首条发现完整落入 390 px 视口，六种宽度均无横向溢出，两版重开通过这项辅助布局检查。


F1 和 F2 下钻无既定速度预算。以同一份 Apple ZIP、截止 `2026-11-12T20:00:00+08:00` 分别签发基准与候选日报。计时边界从筛选 `trajectory_page` 到逐条用 `trajectory_detail` 打开精确冻结引用，排除初始化、SQL 追踪、卡片格式化、网络和浏览器绘制。每个版本／路径独立进程首次调用一次，再用同一连接热读 30 次。下表单位毫秒，附加 SQL 追踪在计时外取样，读取条数为实际返回的 SQLite 行与最终原记录条数。[逐样本、原记录和 SQL 回执](../artifacts/v171_phase5/performance/drilldown-routes.json)

| 路径 | 基准冷 / 热中位 / 热 P95 | 候选冷 / 热中位 / 热 P95 | SQLite 行 / 原记录 基准→候选 |
| --- | ---: | ---: | --- |
| F1 疑似重复跑步 | 42.172 / 0.534 / 0.577 | 42.515 / 1.407 / 1.478 | 3 / 0 → 11 / 2 |
| F2 深睡与站立达标 | 42.777 / 2.004 / 2.110 | 43.929 / 2.014 / 2.117 | 11 / 2 → 11 / 2 |

F1 基准没有任何原记录可下钻，候选两条分别核对到原身份、修订、来源、起止和 5,000 m／1,800 s，耗时比较包含这两条新增读取。F2 两版原记录 ID、修订、来源和原分类值相同。基准卡片把两条均显示成“读数未记录”，候选显示“深睡”“站立达标”及原始类别。只读请求的报告、run 和冻结对象净新增均为 0。

压力档仅重开模式为既有 `--history-only --warm 30`，从同版后端已经核对签发的 31 份合成报告数据库创建独立副本。重开 ID 来自该后端。完成后对输入副本和浏览器工作副本分别执行只读 SQL，核对 `joint_period_report`、`analysis_run`、`workflow_run`、`report_content_object` 四张表的实际增量。独立复跑重新定位当前页面的返回按钮和历史面板并实际点击，在开始计时前等待历史面板就绪。驱动的 300 秒准备上限保持在重开计时之外。重新运行该模式时，以此副本作为 `--database` 并加 `--history-only`。此项只记录重开和下载。

复跑时在临时目录准备三种同源数据库和公用知识库的各档独立 SQLite backup。`$frozen_root` 是目标版本工作树，`$validation_root` 是本轮验证工具所在工作树。`$expected_manifest` 由该工作树的后端工具 `manifest()` 导出，输出目录各用新的路径。下列命令对 `week`、`month` 和三种规模逐一执行。`taskset -c` 的 CPU 分组及每条实际调用见回执。浏览器复跑沿用已配置的 Chromium 与 Playwright 环境。[原负载](repair_performance_pages.md) · [个人合成库生成器](../tools/repair_personal_fixture.py) · [压力合成库生成器](../tools/benchmark_product_data.py) · [正式后端旧预算](product_repair_backend_performance.md)

```sh
cutoff=2026-11-22T00:00:00+08:00
commit=$(git -C "$frozen_root" rev-parse HEAD)
cd "$frozen_root"
PYTHONPATH=src:tools:. python -c 'import json; from product_repair_backend_benchmark import manifest; print(json.dumps(manifest(), indent=2))' > "$expected_manifest"
PYTHONPATH=src:tools:. python tools/product_repair_backend_benchmark.py \
  --synthetic "$backend_fixture" --shared-knowledge-root "$backend_knowledge_copy" \
  --cutoff "$cutoff" --period "$period" --warm 30 --cache-root "$backend_cache" \
  --expected-commit "$commit" --expected-source-manifest "$expected_manifest" \
  --concurrent-load "$backend_load" --output "$backend_output"
PYTHONPATH="$frozen_root/src:$frozen_root/tools:$frozen_root" \
  python "$validation_root/tools/product_repair_browser_benchmark.py" \
  --database "$browser_fixture" --shared-knowledge-root "$browser_knowledge_copy" \
  --source-root "$frozen_root" --cutoff "$cutoff" --period "$period" --warm 30 \
  --concurrent-load "$browser_load" --output "$browser_output"
cd "$validation_root"
python tools/phase5_drilldown_benchmark.py --baseline "$baseline_root" \
  --candidate "$candidate_root" --output "$P5_RUN_DIR/performance/drilldown-routes.json"
python tools/phase5_performance_summary.py --runs "$P5_RUN_DIR/performance" --allow-incomplete \
  --baseline-pressure-browser "$P5_RUN_DIR/performance/baseline-browser-pressure" \
  --candidate-pressure-browser "$P5_RUN_DIR/performance/candidate-browser-pressure" \
  --baseline-browser-history "$P5_RUN_DIR/performance/baseline-browser-history-v3" \
  --candidate-browser-history "$P5_RUN_DIR/performance/candidate-browser-history-v3" \
  --output "$P5_RUN_DIR/performance/official-performance.json"
```

### S4.3 性能例外与定位

百万月后端基准和候选都在保存 `report-multi-period` 对象时命中 SQLite `DataError: string or blob too big`。冷请求到「保存冻结版本」边界为 183.249／181.193 秒，正式成功生成样本各为 0。两版均在 `save_content → save_object → _save_encoded_object` 的单行 INSERT 失败，运行环境 SQLite 3.41.2，长度上限为 1,000,000,000 bytes。两版报表、analysis run、workflow run 和冻结对象各为 0。对应的 Chromium 两版未出现报告身份，任务页面提示未完成或已过期，600 秒是驱动的观察超时。此档是两版共有的冻结失败，待单独处理存储合同和复跑，再核定该档速度。

压力 Chromium 重跑已完成的冷样本依然超过既有 15 秒预算。100k 月基准首次事实／可交互为 184.769／217.679 秒，候选为 184.131／216.163 秒。百万周基准为 237.229／272.441 秒，候选为 233.479／262.780 秒。候选 100k 周为 169.555／198.713 秒。首次事实时间已经越过预算，完成后 DOM 清理只构成其后阶段。100k 月的全流程浏览器两版均在冷读和首个热读后遇到 300 秒最终 DOM 清理超时，百万周两版分别保留 1 和 2 个生成观测后同样超时。100k 周基准在第一个可交互样本之前超时，候选留有 6 个生成样本后也超时。单次超时和不足 30 次的热样本保留原状，预算中不填入 P95。[原样本和未完成阶段](../artifacts/v171_phase5/performance/official-performance.json) · [浏览器前轮故障](../artifacts/v171_phase5/performance/browser-diagnostics.json)

压力仅重开复测另取得基准 100k 周、基准百万周、候选 100k 月三个完整时延分布，冷重开和热 P95 均超预算。各组对应另一版本的补充运行已经退出，无法构成完整对照。保留三组 31 个已核验重开和 12／12／2 份实际逐字节一致下载后，以 SIGINT 停止剩余的补充下载和辅助检查，所有正式压力全流程运行已先行结束。两份独立 SQLite 文件的报告、analysis run、workflow run 和冻结对象计数增量逐组均为 0。

## Phase 5 科学验收

科学状态分别记为 **V1 待独立标注**、**V2 待专业审核**、**V3 来源盘点完成，用途批准仍受限**、**V4 待前瞻观察**。本轮没有新增生产映射、主张或规则批准。独立科学验收尚未通过。用只读快照盘点了当前知识审核状态及动作映射治理账本的聚合行，未查询个人观察结局。公众网络核查只发送文献 DOI 和公开附件 URL。原 Gold、holdout、知识索引和审核事件保留原版本。[只读盘点回执](../artifacts/v171_phase5/science/evidence-inventory.json) · [出版元数据与附件回执](../artifacts/v171_phase5/science/publisher-check.json)

### V1 独立 Gold

| 参考集 | 当前核对与历史分母 | 标注来源、任务与开发重叠 |
| --- | --- | --- |
| v1.3 `source_family_holdout`，v1.4 `rag-eval-1.4.0` 两分区 | 同一个 8 题留出集，历史开发集 30 题。两份回执的 SHA-256 与当前留出文件一致，案号与必需来源 ID 交集均为 0 | 实现者编写，原设计按来源家族与可见开发集分开，覆盖旧 RAG 路由与拒答。两分区共用 8 题，未取得独立盲审 |
| v1.5 Gold-1、Gold-2 | 冻结 SHA-256 逐份匹配，分别 18、21 题，其中两版的共同案号 18。Gold-2 原口径保留 15 排名盲标、1 已暴露诊断、5 确定性探针 | `deepseek-v4-flash` 标注及精排，资料包由实现方选取。Gold-2 已用于工程开发和复跑，覆盖旧指标证据、权利与适用性 |
| v1.5 Gold-3 | 8 题，5 个新指标任务与 3 个既知政策探针。三个查询表达共享同一问题和标注 | 同模型排名盲标。来源家族与既有开发重叠，新来源家族 0 |
| v1.5 Gold-4 | 1 道 Quer 静息心率题，41 个原文单元、11 个 Gold span，按原分母保留 | 一个新来源家族，指标和表达已在开发中使用。同模型盲标，无独立专家核验 |
| 拟议 Gold-5 | 29 个任务、19 个来源家族。首轮一致性质检未通过，未形成可计分冻结集 | 实现方资料评估与 AI 辅助复核。已知历史结果保留原文件 |

本轮 Gold-1–4 的四份 SHA-256 与各自冻结回执相符。资格合格且覆盖本版本的独立冻结题数为 **0**，命中、遗漏、错误、应拒答四类结果均为未评分，分母为 0，比率不适用。既有权利探针、开发者用例和合成训练留在软件验证。历史引用与原评分的分母可在 Phase 0 检索基线逐项核对。[历史检索和分母](../artifacts/v171_phase0/revision-20261206-02/retrieval_baseline_audit.md) · [v1.3 留出定义](../src/healthzip/knowledge/data/rag_holdout.json) · [Gold-5 质检与未冻结结论](v15_prospective_metric_census.md)

交给独立标注者的样本表见下。选样覆盖动作映射与角色、任务和单位匹配的重测证据、前置睡眠／身体关联及反例、版本和撤权、证据不足／拒答。原样本家族、题意、目标及开发暴露在分配前核对，近重和多表达归到同一案号。两位相应领域标注者分别读原文和冻结输入，在看系统输出前登记可答范围、必要证据及必拒答条件。第三位通过留痕裁决分歧。答题版本、输入、许可快照、标准答案、分母定义、K、裁决协议与评分器生成哈希后锁定。已知开发样本另列。评分报告逐题列出可答题的完整命中、证据遗漏、实质错误，以及拒答题的正确拒答与越权作答。误拒另计。引用命中按有效版本和 span 精确比较，语义允许的等效根据在冻结答案中预先列出。分母分列为全部冻结案、应答案、应拒答案及带必需引用的案，另列未决分歧。开发样本和同源重复表达不增加独立分母。[待标样本结构及评分字段](../artifacts/v171_phase5/science/independent-annotation-template.json)

### V2 专业审核

独立专业批准核对结果为 **0**。动作映射在当前默认账本只读查得相应治理事件 0 条，Phase 1 的 52 条胸背候选涉及 19 个动作，仍按待审处理。目录登记的 46 个种子动作、93 条提案、导航肌群与正式批准使用不同口径。生产暴露维持 `mapping_not_approved` 或 `insufficient_coverage`，原始工作组仍可核对。[动作候选与审批合同](v171_phase1_completion.md) · [Phase 2 暴露边界](v171_phase2_completion.md)

| 审核范围 | 证据状态 | 给审核者的缺口 |
| --- | --- | --- |
| 动作到肌群与角色 | 无独立正式批准。合成库已能区分审批、撤销及历史快照 | 对每个动作定义版本与实际器械、角度、握距、ROM 分别确认直接、间接、背景或未知。提供审核人资质、日期、原文版本及证据片段、许可、适用条件、有效范围、撤销机制 |
| 测量可靠性与平台期 | Hopkins 为方法背景。Grgic 审核绑定的可读范围是实测 1RM 的协议边界。未核到适用于个人常规高次数训练的独立重测审核，产品继续给出覆盖和限制 | 为每个任务补齐同人、同动作、设备、负荷口径、单位和协议的预先声明重复测量、原始配对、绝对误差、系统偏差、实用等效界限与适用人群。由独立审核者核验。ICC、群体效应量和其他次数方案不能充当该个人误差 |
| 解释与候选 | `SourceClaim` 127 个版本，117 verified、7 needs_review、3 revoked，均标记 AI 辅助且独立专家 false。`ApplicationRule` 有 55 active、4 draft、38 superseded。active 中 46 条来源解释、5 条记录和复评规则，另有 1 条计划候选与 3 条试验候选。四条候选来自 2026-11-11 的 `1.4.3` AI 辅助审核。TheoryCard 现态 9 draft、11 needs_review | 逐版本核验审核主体与资质、来源和许可、适用人群和限制、用户已声明的真实任务、数值出处、退出及跟进安排。独立裁决须走已有审核流程。沿用现有候选的用户确认、重查权限和时点门禁，有限软件批准不升级为专家批准 |

现有 `phase1` 权利与治理、当前/历史读取权限、适用重测及 W4 行动复评专项使用临时合成库。本轮执行 122 项通过，佐证软件阻断和持久化边界。实际专业批准数量仍取自上述只读盘点。[可靠性适用矩阵](../artifacts/v171_phase2/reliability_evidence_matrix.csv) · [知识审核与候选回执](../artifacts/v171_phase5/science/evidence-inventory.json)

### V3 资料用途绑定

按 Phase 0 的清单核对原 11 份材料 M01–M11，单列追加的 Swinton M12。12 个 DOI 和已存原件 SHA-256 均唯一。M03、M06、M07、M08、M11 在既有库中存在同研究的版本或摘要。每篇的论文、作者稿、出版版和附件按版本／组件权利单列，研究计数仍按工作身份去重。本轮重新核对公开出版信息。未申报新的索引、展示、解释或数值决策批准。CC BY 4.0 所列商业复用条件限许可覆盖的作者自有内容，第三方组件及应用适用性仍按各自证据核验。[Phase 0 逐份溯源、原件指纹和主张候选](../artifacts/v171_phase0/revision-20261206-02/README.md) · [本轮出版记录](../artifacts/v171_phase5/science/publisher-check.json)

| 材料与版本 | 核对定位和允许边界 | 许可、商业和产品用途 |
| --- | --- | --- |
| M01 Helms 等，2020，74:23–42 | pp.23–25 Methods／Results，26–39 原理及局限。RIR／RPE 按实际协议解释 | Crossref 存档 CC BY-NC-ND 3.0，版本字段 unspecified。商业和改编分发受限，保留方法候选，未启用原文展示、解释或数值决策。[出版记录](https://doi.org/10.2478/hukin-2020-0011) |
| M02 Hopkins，2000，30(1):1–15 | pp.1–4 误差定义，5–10 重测与 LoA，12–14 精度与设计。典型误差、系统偏差、ICC 归不同量 | 原件保留权利，未核准全文生产授权。允许方法书目定位，未启用全文展示、解释或数值决策。[出版记录](https://link.springer.com/article/10.2165/00007256-200030010-00001) |
| M03 Grgic 等，2020，6(1):31 | PDF pp.3–4 Methods，4–12 Tables 1–2，13–15 Discussion。`S7 …:s00045` 为结论定位，已核精确绑定 `V15-CLAIM-MEASURED-ONE-RM-RELIABILITY-SCOPE@1.5.0` | CC BY 4.0 条件下可用其覆盖的正文。该 span 仅用于已绑定的 1RM 适用范围解释，不能授权其他协议评价或公斤调整。[期刊与条款](https://link.springer.com/article/10.1186/s40798-020-00260-z) |
| M04 Schoenfeld 等，IUSCA，2021，1(1) | PDF pp.3–14 训练变量和 p.22 共识表。运动人群的一般肌肥大背景 | 期刊正文 CC BY 4.0，组件按其署名单独核对。本版登记候选参考，未启用新解释或剂量建议。[期刊与条款](https://journal.iusca.org/index.php/Journal/article/view/81) |
| M05 Refalo 等，2022 在线／2023 卷期，53(3):649–665 | pp.652–654 方法，655–659 结果，660–664 讨论。接近力竭的肌肥大比较有协议范围 | 正文 CC BY 4.0，出版社列出独立补充 PDF，尚无组件清权。保留候选背景，未启用新解释或数值决策。[期刊、附件与条款](https://link.springer.com/article/10.1007/s40279-022-01784-y) |
| M06 Walsh 等，2020 在线／2021 卷期，55(7):356–368 | pp.356–360 测量与工具，365–367 建议。运动员睡眠只能作相应测量背景 | BMJ 明示无商业复用。现存 `MSTR-S5` 全文为 `reference_original_only_rights_not_granted`，作者补件单列。未启用全文索引、产品展示、解释或对个人负荷给值。[BMJ 正文与条款](https://bjsm.bmj.com/content/bjsports/55/7/356.full.pdf?with-ds=yes#page=1) |
| M07 Craven 等，2022，52(11):2669–2690 | pp.2670–2674 方法，2675–2681 结果，2683–2686 限制。`R4 …:s00067` 与 `s00071` 对应 `MASTER-SLEEP-ORDER@1` | 正文 CC BY 4.0。出版社的 3 份附件单列且未逐组件核准。现有绑定只解释急性睡眠损失及顺序的群体背景，不用于个人因果或公斤数。[期刊、附件与条款](https://link.springer.com/article/10.1007/s40279-022-01706-y) |
| M08 Carter 等，2026 作者接受稿、PMC JATS 与期刊 VOR 331(3):H918–H943 | 作者稿 PDF pp.2–5 原理，采集、预处理与穿戴见 Q2、Q10，当前两条限制性主张共核到 6 个链接、5 个不同 span | 出版社对期刊 VOR 标示 CC BY 4.0。上传稿一般复用仍待核，既存 JATS 执行 `PMC-explicit-text-mining-notice`。当前组件本地全文门禁通过，商业范围拒绝，衍生和再分发未授权。本轮不迁移既存绑定。仅解释协议与方法边界，无恢复分数及个人训练决策权。[出版版与条款](https://journals.physiology.org/doi/prev/20260724-aop/abs/10.1152/ajpheart.00041.2026) |
| M09 Kreher／Schwartz，2012，4(2):128–138 | pp.128–130 术语，临床鉴别及 p.136 建议。历史参考背景 | Sage 期刊页为受限访问、有独立复用许可入口。PMC 可读与 Crossref TDM 链接各有独立范围，一般全文、商业及产品用途仍未获许可。无诊断及训练处方用途。[SAGE 权利](https://journals.sagepub.com/doi/10.1177/1941738111434406#information-rights-and-permissions) |
| M10 López-Vivancos 等，2023，*Applied Sciences* 13(8):5203 | PDF pp.3–4 方法，6–14 Tables 2–3，15–19 讨论。保留研究间斜角、器械和 EMG 结果差异 | 期刊正文 CC BY 4.0，图表按各自组件核对。候选仅用于急性激活背景，未审核为直接／间接组、长期肌肥大或个体剂量规则。[期刊与条款](https://www.mdpi.com/2076-3417/13/8/5203) |
| M11 Pelland 等，2025 在线／2026 卷期，56(2):481–505 | §§2.4–2.6、3.3–3.6、4.1、5。肌肥大与力量的群体周频率、周量和组口径，保留 0、0.5、1 编码的研究语义 | 出版社独家许可。`S8` 只有版本化摘要及元数据。SportRxiv 预印本与 OSF 数据／代码／补件属于同研究，许可逐组件未放行。无新展示、解释和个人剂量权限。[期刊与版本](https://link.springer.com/article/10.1007/s40279-025-02344-w) · [同研究预印本](https://doi.org/10.51224/SRXIV.460) · [配套项目](https://osf.io/6z3xu) |
| M12 Swinton 等，2024，54(6):1579–1594 | pp.1581–1586 §§2.2–3.6、Tables 1–3，pp.1588–1592 Fig.3、§§4–5。五类表现结局、研究层平均每次组数和负荷特异性，记录小样本变向、短期干预、无正式偏倚分级及正文／Table 2 的模型差值不一致 | 正文 CC BY 4.0 有组件例外。一份官方 DOCX 取得 65,267 bytes，与 Phase 0／1 哈希相同、含 OSM 1–4。OSM 2 改编表的专属权利待审。该研究保留群体表现和协议解释候选，未获个人公斤、肌肥大剂量或直接／间接组折算授权。[正式文献](https://link.springer.com/article/10.1007/s40279-024-02006-3) · [OSM 定位与方法核对](../artifacts/v171_phase0/revision-20261206-02/swinton_m12_audit.md) |

Phase 1 另列的 ACSM 2026、Vigotsky 2022、Swinton 2022、三本教材与官方指南／统计背景来源保留各自身份与权限。ACSM CC BY-NC-ND 4.0 受商业与改编限制。Vigotsky 保留急性 sEMG 向长期肌肥大外推的反证边界。Swinton 2022 群体变化尺度不授予个人重测阈值。OSU 改编教材保留具体章节和第三方条款，MacIntosh 仅有已核定的 VO₂ 方法范围，Lanphere 按 CC BY-NC 4.0 作有限背景。重要反例继续保留来源协议和不确定性，睡眠降但力量未变、力量降但睡眠未变和身体指标方向冲突只能作为描述性观测。[追加来源及限定](../artifacts/v171_phase1/rights_aware_evidence_matrix.csv) · [教材和指南章节清单](../artifacts/v171_phase0/revision-20261206-02/chapter_relevance_matrix.csv)

### V4 个人前瞻观察

**待前瞻观察。** 本次没有提供可核对的个人观察授权、已前瞻冻结的指标判断与合格后续记录组合。观察起点、实际结果、窗口和人数无授权输入，合格随访样本分母为 0，未执行个人数据评估。权限、未来随访和具体协议要分别补齐。软件测试使用已有行动复评与预指定参考组机制的合成样本。[前瞻参考组](current_training_flow.md) · [行动冻结及复评合同](repair_actions.md) · [个人观察方法边界](science_v1.3.md)

可执行方案沿用「复盘 → 问题分析 → 选择行动并安排复评」和「复盘 → 行动复评」。授权确认后，由参与者在正常训练前登记一个现有的主要观察对象，例如同负荷、同器械、同计划组位的已完成组次数。开始前冻结行动或观察 ID、具体判断与比较口径、目标／模板／动作／器械及协议版本、负荷单位、时区、基线与随访窗口、复评日期、纳入／排除规则及分析版本。窗口日期和最低可用重复数由观察者在结果可见前提出并记录理由，属操作参数。候选建议、预定计划与实际执行各自记录，观察可沿用正常训练节奏。

只读复评时核对动作、组位、负荷、单位、RIR 原值、发生与可见时间。前置睡眠、身体指标、训练变化、执行偏离及来源／设备变动记录为背景或混杂，缺失分开列。输出基线与随访的有效场次、组数、覆盖、数值和差值，用旧 cutoff 重开核对冻结定义。窗口未闭合时标为阶段观察，条件不匹配、未知执行或样本不足时保留原因和缺口。独立前瞻预测或因果评价另需适用设计、预先规定的模型与审核，合成回放继续作为软件证据。

### 科学盘点命令

```sh
PYTHONPATH=src python tools/phase5_science_inventory.py \
  --knowledge-dir "$knowledge_dir" --training-db "$training_db"
python -m pytest -q --tb=short \
  tests/knowledge/test_v171_phase1_source_rights.py \
  tests/knowledge/test_v15_rights_usage.py \
  tests/knowledge/test_frozen_reading_rights.py \
  tests/training/test_v171_phase1_governance.py \
  tests/training/test_v171_phase2_muscle_exposure.py \
  tests/integration/test_action_outcome_repairs.py \
  tests/integration/test_v171_phase2_performance.py
```

盘点使用 SQLite `mode=ro&immutable=1` 和 `query_only`，源库和理论库没有非空 WAL。训练库只查询 `anatomy_mapping` 事件聚合，保留原文件大小与纳秒修改时间。出版社证据取公开 DOI、Crossref `works/{doi}` 和官方附件，附件比对字节数与 SHA-256。没有复制或提交原始全文。

## 复现入口与交付范围

在虚拟环境安装仓库依赖与 Playwright Chromium。设置新的绝对路径 `P5_RUN_DIR` 存放合成回执。以下 `BASE` 和 `REVISED` 分别指向基准与候选的独立工作树。执行旧报告检查时，`LEGACY46` 与 `LEGACY47` 分别指 `ef01843`、`2b411d2` 的工作树。真实个人健康资料留在原工作区。

```sh
mkdir -p "$P5_RUN_DIR"
python -m pytest -q --tb=short \
  tests/integration/test_v171_activity_progress.py \
  tests/integration/test_v171_phase4_catalog.py \
  tests/integration/test_v171_phase5_report_categories.py \
  tests/training/test_v171_phase4_day_facts_audit.py \
  tests/training/test_v171_phase4_review_binding.py \
  tests/training/test_v171_phase3_review_facts.py \
  tests/training/test_v171_phase5_review_acceptance.py
python -m pytest -q --tb=short tests/integration/test_import_and_analysis.py
python -m pytest --collect-only -q
python -m pytest -q --tb=short
ruff check --no-cache src app.py tests
node --check src/healthzip/ui/strength_component/workbench.js
git diff --check
git diff --check 078e2874023e29ea95f0892a11b98a54b6b79b68 bfc5328b6f2a60204d79c32dc4a2054ed970d49f
```

截止替换的基准诊断使用同一份候选断言，应用模块和现有测试依赖均从基准工作树读取。候选正例由上面的 `test_v171_phase3_review_facts.py` 执行。

```sh
cp "$REVISED/tests/training/test_v171_phase3_review_facts.py" "$P5_RUN_DIR/phase3_cutoff_probe.py"
(cd "$BASE" && PYTHONPATH=src:.:tests/training python -m pytest -q --tb=short -c pyproject.toml \
  "$P5_RUN_DIR/phase3_cutoff_probe.py::test_phase3_one_cutoff_excludes_inputs_inserted_between_three_actions")
```

本轮分片使用 `python -m pytest -q --tb=short --basetemp <独立临时目录> <分片文件>`，每个工作进程使用独立源码副本。全局和分片的实际收集清单可用以下命令互证。

```sh
python - "$REVISED/artifacts/v171_phase5/pytest-nodeids.json.gz" <<'PY'
import gzip
import json
import sys
from collections import Counter

with gzip.open(sys.argv[1], "rt", encoding="utf-8") as stream:
    proof = json.load(stream)
global_nodes = proof["global"]
shard_nodes = [node for shard in proof["shards"].values() for node in shard]
assert Counter(global_nodes) == Counter(shard_nodes)
assert len(set(shard_nodes)) == len(shard_nodes) == len(global_nodes)
print(len(shard_nodes))
PY
```

```sh
PYTHONPATH=src:. python tests/training/phase5_report_browser.py \
  --mode baseline --app-root "$BASE" --workspace "$P5_RUN_DIR/base-issued" --output "$P5_RUN_DIR/base-browser"
PYTHONPATH=src:. python tests/training/phase5_report_browser.py \
  --mode legacy --workspace "$P5_RUN_DIR/base-issued" --output "$P5_RUN_DIR/reopened"
PYTHONPATH=src:. python tests/training/phase5_browser_matrix.py --output "$P5_RUN_DIR/matrix"
PYTHONPATH=src:. python tests/training/phase5_catalog_browser.py --output "$P5_RUN_DIR/pagination"

(cd "$LEGACY46" && PYTHONPATH=src:.:tests/training python -m phase4_legacy_report_check seed --workspace "$P5_RUN_DIR/legacy46")
(cd "$LEGACY47" && PYTHONPATH=src:.:tests/training python -m phase4_reaudit_legacy_check seed --workspace "$P5_RUN_DIR/legacy47")
for mode in check browser; do
  PYTHONPATH=src:.:tests/training python -m phase4_legacy_report_check "$mode" --workspace "$P5_RUN_DIR/legacy46"
  PYTHONPATH=src:.:tests/training python -m phase4_reaudit_legacy_check "$mode" --workspace "$P5_RUN_DIR/legacy47"
done
```

功能回归使用正式导入、服务、SQLite 冻结和 `app.py` 阅读入口。原工作区保护清单的 859 个数据库、旁车、资料、归档及原未跟踪文件的字节数和纳秒修改时间与开工时一致。公开回执仅保留合成测试记录、可公开来源的审核盘点与完整性摘要。运行日期为上海时间 2026-12-07 至 12-08。最终 GitHub 分支包含受验产品及此后的验收脚本、证据与文档，实际提交区间也执行 `git diff --check`。[原工作区保护核对](../artifacts/v171_phase5/workspace-protection.json)
