# HealthZIP v1.7.1 Phase 2 交付报告

交付状态为 **COMPLETED_WITH_GATES**。执行分支为 `feat/healthzip-product-redesign`，本地及 GitHub 起点为 `916ebdea25a8dd1c82ae2856bb172946abf5c426`。Phase 2 新增分析事实使用既有训练事件、身体和 Workout 来源修订、分析运行及报告冻结。现有 77 项 MetricResult 沿用注册合同。 [定向差异](../artifacts/v171_phase2/targeted_delta.md)

## 肌群暴露

以可见截止回放训练组，以发生时点核对正式映射审核事件、精确版本、证据片段、许可、可见时间、有效区间、撤销及实际条件。工作组资格和父组归并沿用 `prepare_strength` 和 STR-01。direct、indirect、context-only、unknown、unresolved、not applicable 和冲突按原因保留。按场次去重频率，按父组 ID 并集构造父目标视图。

默认工作区的正式审定事件数为 **0**，经只读计数核对。当前生产定量暴露为 `unavailable`，无已核验映射时提供 `mapping_not_approved`。候选、导航区域及上游标签不产生解剖归属。v1.4 快照沿用 STR-05/06 读取，角色和来源独立于 Phase 1 解剖目标序列。合成测试中的直接、间接和背景角色用于检验软件边界。 [肌群暴露合同](../artifacts/v171_phase2/muscle_exposure_contract.md)

## 动作表现及目标

固定负荷次数、时长和距离按原动作、版本、条件、器械、负荷口径与协议形成独立序列。同一场次的可比参考来自显式选择和既有参考规则，原组的负荷、次数、RIR/RPE、质量和组序可回查。动作和场次的显式历史目标组织各自动作轨迹，目标来源、修订和未分配情形一并保存。动作层记录可呈现同向、分化、单动作或覆盖不足。局部适应在缺合格形态测量时标为 `not_measured`。 [表现序列合同](../artifacts/v171_phase2/performance_series_contract.md)

平台期先区分改善信号、未见明确变化、下降信号、未确认平台期和数据不足。符合协议的重复测量误差、预设实际意义范围、覆盖、时间结构和模型假设齐备时，才可能输出 `possible_plateau_supported`。Theil–Sen 斜率用于描述，OLS 区间及 MDC 按各自的适用条件核查。现有 1RM 或群体效应文献只在匹配的测量或研究范围内使用。 [可靠性证据矩阵](../artifacts/v171_phase2/reliability_evidence_matrix.csv)

## 身体关联与非力量活动

固定规格覆盖训练前睡眠、RHR、SDNN、RMSSD、夜间 SpO₂ 背景、体重、身体组成及 VO₂ 与有氧。事件时序、可见修订、同来源设备与测量协议、缺失和覆盖随关联事实保存。竞争性解释保留支持、反向事实、时序与混杂限制。当前关联输出为探索性观察。 [关系规格](../artifacts/v171_phase2/association_specs.json) · [关联验证](../artifacts/v171_phase2/association_validation_matrix.csv)

跑步、游泳及椭圆机从 Workout 主记录的可见修订生成分运动序列。可得单位和条件支持距离、时长、速度或配速；缺测按原记录保留。运动时长、距离及强度的测量条件随系列身份保存。 [活动合同](../artifacts/v171_phase2/activity_performance_contract.md)

## 接入与验证

周/月报告的详情保存 `TrainingLongitudinalProfile`，读取预览保留事实 ID、覆盖及可用状态。对显式日历窗口可调用 `analyze(..., include_training_longitudinal=True)`，并以原 `persist()` 保存。后续审核、Workout 修订及目标更新由新运行读取，旧冻结的对象保留原始内容和散列。

409 项专项及相邻回归通过，包含 68 项新增测试。全量 3,012 项中 3,011 项通过，唯一失败是已独立复现的历史睡眠导入基线断言。Ruff 和差异检查通过。测试使用隔离数据库，真实训练库和知识库保留原状态。Phase 0、Phase 1 工件、原有未跟踪资料、PDF、缓存和备份均保留。生产数值暴露依赖真实批准及可核验来源。个人重复关联和适用的生产重测合同仍需要真实证据。

测试与基线失败的准确结果见 [测试回执](../artifacts/v171_phase2/test_receipt.md)。完整修改文件、门禁及生产保护状态见 [机器回执](../artifacts/v171_phase2/phase2_completion.json)。
