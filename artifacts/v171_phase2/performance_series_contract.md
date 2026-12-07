# 动作表现、目标与可靠性合同

`build_performance_profiles()` 消费同一 `TrainingService.history_as_of()` 输入及其训练事件。`session_as_of()` 复用按场次分组的事件前缀，目标采用组开始时可见的场次计划和动作计划。原始 Outcome Domain、来源、修订、有效期进入观察点。缺失、尚未生效及已到期的选择记为 `unspecified` 并保留原因。场次只指定一个目标时可继承，场次多个目标而缺少动作分配时返回 `target_assignment_ambiguous`。

## 动作序列

- `reference_rows()` 按已记录的前瞻政策确认工作组。显式前瞻引用优先。动作、定义和模式在每场只采一个参考观察，多个合格候选按歧义处理。`ordinary_review()` 同时保留普通实际组的轨迹及组位分层。
- `analysis_task()` 与 `outcome_series()` 保留固定负荷次数合同。动作定义、物理条件、器械、负荷口径、侧别、ROM、设置、组位及努力、节奏和休息协议决定可比性。负荷改变会产生独立端点序列。同一任务可另读由 `load_change()` 产生的前后分量变化。
- duration 和 distance 采用独立的任务、固定负荷、秒和米端点。符合记录条件的自重时长或距离组保留明确无外部负荷的身份。疼痛、技术限制、质量不足、组冲突或不可见记录不纳入参考序列。
- 每个观察保留原始 RIR、限定符、区间及 RPE，并与实际休息、表现端点和负荷同时呈现。缺 RIR 保留空值。负荷上升而次数下降、次数上升而已记 RIR 下降，作为分量存在取舍的事实呈现。

## 历史目标表现

`user_intent_target_profiles` 按有效目标版本分开。每个目标保留实际纳入和排除的动作、独立序列、方向、可靠性及对应支持或反向观察 ID。所有可用轨迹均改善时才输出 `concordant_improvement`，仅一项动作返回 `single_exercise_only`，动作方向分化返回 `heterogeneous`。组量、动态表现和局部形态测量是独立事实。缺少局部形态测量的目标输出 `measured_adaptation=not_measured`。

## 平台期门禁

默认只报告观察值、以真实间隔计算的 Theil–Sen 描述性斜率，以及 `progressing_signal`、`no_clear_change`、`declining_signal`、`possible_plateau_unconfirmed` 或 `insufficient_data`。斜率无显著性结论。反复相同的记录可支持待确认提示，时间跨度和观察数仍由具体协议规定。

`protocol_reliability` 可按序列 ID 传入结构化专用证据。内部重测使用原组 UUID 查询隔离账本。每组必须在执行前的草稿计划中登记同一个 `repeat_measurement_design_id`，与证据中的 `declaration_id` 一致。测量必须来自独立场次、按序执行、结果在分析截止前可见、与分析期使用同一任务、完整协议、端点、负荷和单位。误差估计排除可识别的系统偏差和同分析序列场次复用。外部 TE、SEM 或 LoA 需要精确 Source/Version/Span、适用性、许可、误差定义和独立稳定方差设计。ICC 或群体效应量不提供单次个人测量误差。

有适用误差时还需前瞻声明的实际意义边界、协议指定的最小独立场次、跨度和覆盖度，以及独立同方差近似 Gaussian 误差与线性趋势的证据。OLS 残差以协议预设的滞后 1 相关界限筛查，重复日期和超界或无法识别的序列依赖均关闭区间。只有条件性区间完全位于预先声明的等效范围时提供 `possible_plateau_supported`。MDC95 仅在同协议的独立稳定、近似正态误差条件下按 `1.96 × √2 × TE` 展示。该区间和阈值均保留方法、识别范围及证据 ID。

[可靠性证据矩阵](reliability_evidence_matrix.csv) · [实现](../../src/healthzip/analytics/training_performance.py) · [隔离验收](../../tests/integration/test_v171_phase2_performance.py)
