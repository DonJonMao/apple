# Phase 2 定向基线核查

执行基线为 `916ebdea25a8dd1c82ae2856bb172946abf5c426`。本地与 `origin/feat/healthzip-product-redesign` 起点一致。Phase 1 的完成回执、注册表及胸背候选档案保留原始身份。回执登记 46 个种子动作、93 条提案、19 个胸背动作的 52 条候选、22 条未解析目标线索及 0 条正式批准映射。9 个 Outcome Domain 沿用独立领域注册表。 [Phase 1 回执](../v171_phase1/phase1_completion.json)

| 现有入口 | 实际事实与最小扩展 |
|---|---|
| `TrainingService.history_as_of` | 以可见截止回放训练组、修订、删除及冲突。Phase 2 请求来源事件 ID 和录入时点，既有调用输出维持原合同。 |
| `TrainingService.session_as_of` | 以训练时点重建场次和动作计划，提供显式目标、来源和修订。报告向表现计算传入同一事件批次。 |
| `prepare_strength` / STR-01 | 扁平化既有完成、角色及组结构后，以工作父组归并。新版暴露复用同一归并和可测量资格。 |
| `freeze_mapping`、`AnatomyReview.get` | 现有绑定校验器和审核账本提供冻结身份。暴露读取增加组发生时点的许可、证据、事件、内容、条件和版本一致性核验。 |
| `_frozen_muscle_mapping`、STR-05/06 | 维持 v1.4 旧字符串的已冻结读取。版本化暴露事实使用 Phase 1 解剖 ID，分开保存来源和计数。 |
| `analysis_task`、`outcome_series`、`reference_rows`、`load_components`、`load_change`、`ordinary_review` | 复用实际条件、固定负荷次数、参考选择、负荷向量及描述事实。持续时间和距离增加独立端点。 |
| `build_sleep_strength`、`common_context` | 以实际结束的睡眠和训练时间建立证据，沿用已有睡眠声明、候选筛选和原组引用。Phase 2 关联再应用预设结局和整场去重。 |
| `analyze_body_metric`、`change_layers`、`samples_as_of` | 沿用单位、来源协议、身体读数、区间及来源修订边界。可选来源修订 ID 用于冻结证据。 |
| `build_multi_period`、`analysis_run`、冻结报告对象 | 复用日历范围和冻结对象。增加有版本的 `training_longitudinal_profile`，完整事实从报告详情读取。显式分析调用可以在同一分析运行中保存它。 |

`workout` 主记录已有来源修订。历史运动进展只消费主记录。现有附表参与明确的当前清单用途，历史进展不查询附表。基线隔离复现了合成历史睡眠失败，见测试回执。
