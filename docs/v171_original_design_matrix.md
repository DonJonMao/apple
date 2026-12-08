# HealthZIP v1.7.1 §12 原编号验收对照

原始设计文档的 SHA-256 未在本次可访问的附件或检出中匹配到。原断言依据本轮任务书提供的 §12 全部 48 项及 R1–R9。12.4.1 核对胸日三动作，12.4.2 单独核对共享截止，12.4.3 同时核对可见性和各动作的原始数值。12.4.8 核对开练后的锁定，12.4.9 核对练中新增，12.4.10 核对自由修改后保存。旧回顾字节兼容另在 12.5.8 核对。[本轮交付和运行口径](v171_original_design_completion.md)

表内 `test_` 为 pytest 唯一测试名或参数场景。两视口回执中的正例使用合成数据和实际下载。生产内容的独立审核单列。

## 12.1 动作与肌群

| 原条款 | 原断言 | 正式入口 | 运行证据，正例与负例 | 结果 | 尚缺什么 |
| --- | --- | --- | --- | --- | --- |
| 12.1.1 | 平板、上斜、夹胸有独立映射 | 训练目录、审核账本、新增动作 | `test_p5_three_action_review_order_changes_only_before_binding` 核对三个独立定义、器械和提案。`test_real_catalog_navigation_tags_and_proposals_do_not_bind` 验目录标签不能占用批准映射。R3 审核后的合成新增动作有具体冻结版本。 | 独立目录和提案通过，生产正式映射待外部证据 | 19 个动作的候选资料、适用性、专业审批。见 R9 |
| 12.1.2 | 角度、器械改变后重新核对适用性 | 工作台新增动作和实际条件、日报 | `test_r3_workbench_add_uses_licensed_approval_and_respects_changes` 的一致条件路径采用合成批准。`test_applicability_blocks_mismatched_or_missing_conditions` 与 `test_matching_approval_still_checks_set_conditions` 覆盖不同器械、30° 台面和缺条件。 | 软件通过 | 生产逐动作适用范围 |
| 12.1.3 | 审核和覆盖均满足才有定量 | 日报肌群和动作、审核账本 | `test_approved_parent_chain_is_counted_once_and_frequency_uses_sessions` 可回读合成批准和原父组。`test_proposals_and_navigation_never_allocate_a_target` 验计划和目录提案不产生定量。 | 软件通过 | 生产专业审核 |
| 12.1.4 | 映射版本可追溯，旧冻结保持可读 | 历史报告与新场次 | `test_frozen_report_keeps_exposure_while_new_freeze_observes_revoke` 比对旧版原组与新报告门禁。`test_persisted_revocation_and_concurrent_revision_keep_frozen_report` 比较冻结的第 2 修订和随后撤销的第 3 修订。 | 软件通过 | — |
| 12.1.5 | 多目标、分段父组按作用域去重 | 日报、周月报肌群和动作 | `test_r3_calendar_counts_roles_and_distinct_sessions_and_days` 分别核对角色及场次和天数。`test_approved_parent_chain_is_counted_once_and_frequency_uses_sessions` 验跨目标可各自出现，重复分段不会让全局多计。 | 软件通过 | — |

## 12.2 动作表现和覆盖

| 原条款 | 原断言 | 正式入口 | 运行证据，正例与负例 | 结果 | 尚缺什么 |
| --- | --- | --- | --- | --- | --- |
| 12.2.1 | 三动作均进步时显示一致方向 | 周月报概览、动作轨迹 | `test_p5_chest_performance_retains_each_action_direction_and_original_unit[three-up]` 核对三条次数增加及各自原组单位。同测试 `[flat-up-down]` 阻止将部分进步归成全部进步。 | 软件通过，独立人体效度待外部证据 | — |
| 12.2.2 | 三动作均稳定时显示各自观察 | 周月报筛选和详情 | `test_p5_chest_performance_retains_each_action_direction_and_original_unit[three-stable]` 的三条平线与 `[three-up]` 的三条上行区分。R2 双视口及下载补查稳定时的可靠性限制。 | 软件通过 | — |
| 12.2.3 | 一稳一升一降时保留分化 | 周月报发现和原组下钻 | `[flat-up-down]` 跟踪三条原值并判为分化，`[three-stable]` 不显示分化。R4 下载与实际点击回到同一批记录。 | 软件通过 | — |
| 12.2.4 | 单动作历史只陈述局部覆盖 | 工作台、周月报动作筛选 | `[one-action]` 保留唯一动作轨迹。F4 `test_f4_within_one_action_stays_separate_from_single_observation` 核对计划 2、有历史 2、能比较方向 1。第二动作原组 7 次可回查，第一动作的 40 kg 和 60 kg 方向分化属于动作内部。 | 软件通过 | — |
| 12.2.5 | 条件改变后分开比较 | 工作台历史原组、周月报动作轨迹 | `test_condition_change_separates_tasks` 核对器械、负荷口径、握距、角度及 ROM。F2 实际计时与计距分别保留 30→45 秒、30→45 米及 60 kg，缺协议仍可查原值。F3 `test_signed_summary_uses_current_groups_and_keeps_each_load_track` 核对本周 60 kg 与较早 40 kg 的两条轨迹，另测本期只有一点。 | 软件通过 | — |
| 12.2.6 | RIR 未填时保留缺失 | 动作原组和报告比较 | `test_repetition_load_and_effort_tradeoffs_are_preserved` 对照同条件可比与 RIR 缺失的 `component_missing`。`test_at_least_rir_retains_the_entered_value_and_open_interval` 核对已填下界 4、未填上界。 | 软件通过 | — |
| 12.2.7 | 重量与次数权衡各自保留 | 周月报动作详情 | `test_repetition_load_and_effort_tradeoffs_are_preserved` 核对 `60 kg × 8` 与 `65 kg × 6`，并拒绝以次数单轴合并不同负荷的两组。 | 软件通过 | — |
| 12.2.8 | 训练频率可变，按原实绩比较 | 月报多期变化、轨迹 | `test_p5_more_sessions_do_not_mean_an_improvement_in_constant_performance` 验后一期 2 场对前一期 1 场，次数均为 8。R4 另外在实际周月报核对两场同日与不同训练日。 | 软件通过 | — |
| 12.2.9 | 映射覆盖不足时保留分母与原因 | 日报暴露、工作台练前 | `test_phase3_exposure_projects_phase2_partial_and_true_zero` 验分母 2，1 个已量化父组的间接真零，剩余未映射。`test_proposals_and_navigation_never_allocate_a_target` 对照全无批准。 | 软件通过 | 生产逐目标覆盖 |
| 12.2.10 | 不产生肌群表现总分 | 月报肌群摘要、动作轨迹 | `test_p5_chest_performance_retains_each_action_direction_and_original_unit` 逐条断言单位、原组及变化方向，目标对象 absence 断言可在重量、次数、e1RM 或总分被加入时失败。 | 软件通过 | — |

## 12.3 误差与竞争性解释

| 原条款 | 原断言 | 正式入口 | 运行证据，正例与负例 | 结果 | 尚缺什么 |
| --- | --- | --- | --- | --- | --- |
| 12.3.1 | 重复实绩未见明确进步 | 周月报概览和筛选 | `test_formal_flat_history_is_descriptive_in_catalogue_and_detail` 核对 2／3／4 天及跨周等次数均为描述，无匹配校准没有模型区间。R2 双视口对照匹配可靠性时出现等效模型文字。 | 软件通过 | 真实已授权同协议校准 |
| 12.3.2 | 变化小于有依据的重复性界限 | 正式周月报可靠性详情 | `test_formal_reports_resolve_reviewed_calibration_by_cutoff` 保留非零原始差和低于合成界限的判断，高于界限表现独立。错协议／无审核对照拒绝判断。 | 合成入口通过 | 真实已授权同协议校准 |
| 12.3.3 | 变化高于有依据的重复性界限 | 正式周月报可靠性详情 | 同一正式入口分别核对超误差但仍在实用范围内，以及同时超过误差和实用范围。门槛或模型假设不全的变体保留观察而不出同等结果。 | 合成入口通过 | 真实已授权同协议校准 |
| 12.3.4 | 不能用 1RM 的误差解释工作组次数 | 正式周月报可靠性详情 | `test_formal_reports_downgrade_missing_or_insufficient_contract_authority[one-rep-max]` 拒绝错配，同动作、同工作组任务和单位的合成合约才产生区间。 | 软件通过 | 真正工作组重测证据 |
| 12.3.5 | 睡眠降而力量正常，保留反例 | 周月报竞争性解释、原事实与下载 | `test_signed_periods_pair_stable_work_groups_and_identify_both_counterexample_endpoints` 对齐稳定组 UUID、数据库行号、修订和事件。周月报各 3 场，11 月 18 日短睡 350 分钟、实绩 10 次，明确对照 11 月 17 日 480 分钟、10 次。错配或歧义逐场排除。 | 软件通过 | — |
| 12.3.6 | 力量降而睡眠正常，保留反例 | 周月报竞争性解释、原事实与下载 | F1 实际签发以 11 月 17 日 480 分钟、10 次对照 11 月 19 日 480 分钟、8 次。两端保持原组、日期和次数单位，文字明确两场日期。`test_p5_strength_drop_on_equal_typical_sleep_preserves_both_original_facts` 另验 450→450 分钟与 10→8 次。 | 软件通过 | — |
| 12.3.7 | RHR、SDNN 与训练表现可不一致 | 周月报练前证据和训练配对 | `test_p5_rhr_sdnn_and_actual_improvement_can_disagree_without_a_causal_claim` 保留 RHR 60→68、SDNN 41→26 和实际训练 10→12 次。`test_physio_pairs_are_ordered_revision_safe_and_separate_by_metric_protocol_and_device` 拒绝异设备和晚到值。 | 软件通过 | — |
| 12.3.8 | 稀疏 SpO₂ 保留原时间点 | 身体轨迹、周月报身体说明 | `test_night_spo2_stays_a_preserved_timepoint` 录得合法睡眠内 0.97，排除结束边界和非睡眠点。此点不构成力量配对或整夜血氧结论。 | 软件通过 | — |
| 12.3.9 | 晚到事实不进入过去已签发对象 | 周月报、原训练回顾与历史链接 | `test_body_only_week_and_month_keep_observation_without_relationship_and_survive_late_revision` 比对原 81 kg 的身份、后来修订和既有下载字节。`test_p3_09_newest_authority_and_backdated_late_actual_cannot_cross_cutoff` 对照晚入账训练事实。 | 软件通过 | — |
| 12.3.10 | 缺失保持缺失 | 周月报、日报肌群覆盖 | `test_spec_registry_is_fixed_and_missing_is_not_zero` 检查空库每种关系与每类侧边，`test_r3_calendar_counts_roles_and_distinct_sessions_and_days` 验已审核覆盖真零，与条件未定及缺映射分别表示。 | 软件通过 | — |

## 12.4 整场训练回顾

| 原条款 | 原断言 | 正式入口 | 运行证据，正例与负例 | 结果 | 尚缺什么 |
| --- | --- | --- | --- | --- | --- |
| 12.4.1 | 胸日按三独立动作回顾 | 训练工作台生成回顾 | `test_p5_three_action_review_order_changes_only_before_binding` 核对平板、上斜和夹胸三动作及身份。R5 浏览器对照背部只有一项，不能被胸部的三项计数掩盖。 | 软件通过 | — |
| 12.4.2 | 三个动作共享一次截止 | 工作台签发、训练摘要读取 | `test_phase3_one_cutoff_excludes_inputs_inserted_between_three_actions` 证明三动作同截止均读到当时 8 次，中途才写入的 12 次只在重析可见。R5 读取同一工作台截止。 | 软件通过 | — |
| 12.4.3 | 整场动作全部可见，各自动作的实际与计划数值独立 | 工作台摘要、动作和原组 | `test_p5_three_action_review_order_changes_only_before_binding` 匹配 60×8、45×10、20×12 kg 三份计划和 55×7、40×9、17.5×11 kg 三份历史原组。R5 双视口显示与冻结顺序一致，组位置不算额外动作。 | 软件通过 | — |
| 12.4.4 | 多个目标分别计数，未分配保持歧义 | 工作台练前摘要 | `test_phase3_goals_preserve_scope_priority_default_and_unresolved_states` 与 R5 真实 UI 对照明确的胸 3 动作、背 1 动作和未分配的动作，不自动选目标。 | 软件通过 | — |
| 12.4.5 | 单个可比动作必须说明证据有限 | 工作台练前摘要及其轨迹 | F4 在同一签发的两个视口核对 2 个计划动作、2 个有历史和 1 个能比较方向。原 7 次可从轨迹与历史双路径核对。另测两个独立动作同向／反向、同日多测、多组位、两个目标及无分配。 | 软件通过 | — |
| 12.4.6 | 未审核映射仍能训练 | 工作台保存实际组、日报 | `test_r3_workbench_add_uses_licensed_approval_and_respects_changes` 对照合成采用批准与无审批仍可记组，冻事实中只采用合格版本。`test_proposals_and_navigation_never_allocate_a_target` 不允许未审核提案分配定量。 | 软件通过 | — |
| 12.4.7 | 开练前重排可以重新签发 | 工作台排序及回顾 | `test_p5_three_action_review_order_changes_only_before_binding` 检查合法新顺序、不同签发 ID，并核对旧顺序没有被覆盖。 | 软件通过 | — |
| 12.4.8 | 开练后停止自动重算 | 工作台首工作组及冻结回顾 | `test_legacy_browser_worker_cannot_publish_after_first_work_save` 阻止迟到后台签发。`test_p5_three_action_review_order_changes_only_before_binding` 对照开练前可签发和开练后首工作组锁定。 | 软件通过 | — |
| 12.4.9 | 开练中可以新增动作 | 工作台普通新增动作 | `test_p5_three_action_review_order_changes_only_before_binding` 在锁定后另加深蹲并核对新实例，原三动作冻结列表不包含该新增实例。 | 软件通过 | — |
| 12.4.10 | 开练后可以自由修改并保存实际 | 工作台编辑实际及历史 | 同一测试核对 40 kg × 7 次修订到 6 次，新实际回读为 6，旧版本和冻结回顾保留原值及身份。 | 软件通过 | — |
| 12.4.11 | 首次训练按无历史情况处理 | 工作台练前与实际组保存 | `test_p3_05_conflicts_do_not_become_reference_and_empty_actions_remain_recordable` 验 `no_history`、空数值候选以及原 8 次计划仍可保存实际。带合格历史的对照有可追溯的前次原组。 | 软件通过 | — |
| 12.4.12 | 空偏好保持空 | 工作台版本化请求和签发快照 | `test_r5_focus_preferences_are_nullable_and_frozen_without_rule_effect` 对比空值与明确允许的关注字段。空值留空，关注字段不能变成选定目标或计算指令。 | 软件通过 | — |
| 12.4.13 | 身体背景不直接调公斤 | 工作台候选及原始身体资料 | `test_p5_visible_body_values_do_not_change_reviewed_load_options` 用有／无 RHR 79 的两次有效签发对照事实 ID、上次参考、候选重量与次数。 | 软件通过 | — |

## 12.5 科学资料、阅读和异步恢复

| 原条款 | 原断言 | 正式入口 | 运行证据，正例与负例 | 结果 | 尚缺什么 |
| --- | --- | --- | --- | --- | --- |
| 12.5.1 | 原 11 份资料按研究身份去重 | 两库来源目录和文献盘点 | `original_design_science.py` 验 11 个唯一 DOI 和原件指纹。M03、M06、M07、M08、M11 的摘要或稿件复用既有身份，重复版本不进入分母。M12 额外列明。 | 清单通过 | — |
| 12.5.2 | 重要主张能追到原文版本及定位 | SourceClaim 证据详情和审计 | 逐份列版本、章／页／段或原有 span。既有 S7 仅测量 1RM 和 R4 有限睡眠次序可稳定定位。无绑定的候选行明示待核，不能沿用临近研究或摘要作批准。 | 部分，待外部证据 | 逐条原文 span、适用性、独立审核 |
| 12.5.3 | 许可、组件和商业用途逐项独立核查 | 来源许可、报告依据 | `test_component_rights_and_usage_scope_checked_separately` 对照合成准许与第三方组件限制。来源回执列出产品解释候选、逐件权利和未经许可的数值用途。 | 部分，待外部证据 | M08 商业授权、M12 OSM 2 等组件证据 |
| 12.5.4 | 未审核主张不进入数值建议 | 现有知识规则授权和工作台候选 | `test_rule_activation_and_frozen_use_recheck_claim_span_rights` 对照合成批准允许的证据与未核权、撤权后禁止。R2 错协议、晚批准仍输出描述。 | 软件通过 | — |
| 12.5.5 | 简版、详版、审计同源 | 周月报概览、详情、审计与下载 | F1 睡眠反例、F2 原单位、F3 本期负荷方向分别双视口核对实际下载及同一冻结事实。`test_real_frozen_audit_allows_legal_refs_and_withholds_after_rights_change` 核对撤权后的依据限制。 | 软件通过 | — |
| 12.5.6 | 完整轨迹可以到达准确的原记录 | 历史或当前报告完整轨迹 | F2 按真实秒／米回查组号、负荷、修订和 UUID。F3 分别下钻两种负荷。相邻多组夹具另核对分页后的第 23 组 62 kg。`test_catalogue_deep_links_are_report_members_and_user_owned` 及 R6 保留跨报告错误链接缺项提示。 | 软件通过 | — |
| 12.5.7 | 普通正文不泄漏内部标识 | 报告默认页面、下载、审计 | `test_new_signed_body_and_reading_omit_internal_values_but_audit_keeps_them` 验正文留原读数与人可读来源，内部哈希与原主键仅审计可见。R4 另读实际 Markdown。 | 软件通过 | — |
| 12.5.8 | 可重开旧冻结报告 | 历史列表和原书签 | R6 实际下载不同报告 A／B 并匹配各自原文件，错误归属保留原提示。跨版本重开、审计、下载均验证只读及旧字段缺失。 | 软件通过 | — |
| 12.5.9 | 异步生成时切页可恢复原请求 | 复盘发起、切换总览再返回 | `test_p4_pending_report_survives_application_navigation` 与 Chromium 相邻异步回执核对同一请求、按钮状态和最终唯一报告。并发重复点击不可增写第二份。 | 软件通过 | — |
| 12.5.10 | 报告失败后可继续训练 | 训练工作台和报告重试 | `test_p4_failed_worker_can_retry_and_does_not_hold_training_write_lock` 注入失败，原 8 次及后续实绩可记，同请求可重试。`test_mid_member_insert_failure_rolls_back_report_and_retries_once` 另核四表原子性。 | 软件通过 | — |

## §5、§7、§8 复审补充

- §5 和 §6 的竞争性解释使用同一份已签发训练组与睡眠配对。原组 UUID 与来源行号、修订及事件分别留存。F1 相同星期和月份均复现、签发、下载并下钻，保留协议、歧义及可见性负例。
- §7 的练前回顾分开显示计划动作、历史动作和方向覆盖。F4 同一动作的多个组位或实例只计一个，单日两次实际保留原组，跨日期才报告方向。F2 的时长和距离保留各自单位，普通工作台可打开这些冻结轨迹。已签发的旧回顾按原账本身份读取。
- §8 的周月报概览与下载按本期确有原组的具体轨迹出句。F3 周报给出 60 kg 的两次本期记录，月报分列两个负荷。原位方向和发现链接一并核对。

[本次 F1–F4 复审及性能复测](v171_f1f4_review.md)
