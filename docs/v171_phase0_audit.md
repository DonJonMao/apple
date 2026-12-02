# HealthZIP v1.7.1 Phase 0 审计报告

审计日期：2026-12-02
审计对象：`/home/sn_maozhifang/apple`
分支：`feat/healthzip-product-redesign`
HEAD：`cbd0fd92164b7d8ef2f065ca3348a550f82ea86e`
设计基线：`cbd0fd92164b7d8ef2f065ca3348a550f82ea86e`。HEAD 与基线一致。

## 执行摘要

本轮只完成 Phase 0 审计和实施准备。12 份预期科学 PDF 均在 `资料/` 找到，逐份记录 PDF 页数、字节数、SHA-256、标题/作者/DOI、正文抽取状态和去重判断。M11 Pelland 与 M12 Swinton 是两个独立 DOI 和独立研究问题，未合并。M12 的正式身份、CC BY 4.0 声明、295 项研究、535 个训练组、6710 名参与者、五个表现结局、Bayesian mixed-effects/ELPD-LOO 方法和限制已核对。M12 的 OSM 1–4 未随本地资料提供，标记 missing/unavailable。

当前状态为 **PARTIAL**。部分许可范围尚未完成逐组件核验，全部 46 个动作的 93 个肌群参与提案仍未审核，系统尚无完整 Outcome Domain 和整场统一 cutoff 合同。这些事实阻塞 Phase 1–3 的生产实现准备，但不阻止本轮已完成的代码、资料、知识库和报告结构审计。

## 当前仓库状态

- `git status --short` 在审计开始时仅显示用户提供的未跟踪 PDF、DOCX 和 MD，未发现生产代码改动。
- `.local/` 含生产/合成 SQLite、SourceLibrary、TheoryLibrary、知识缓存和备份。只读核查，未清空、重建或写入。
- 生产代码位于 `src/healthzip`，现有训练、分析、知识、工作流和 UI 模块均按实际路径核对。
- 保护清单见 `artifacts/v171_phase0/protected_files.json`，状态快照见 `repository_state.json`。

## 已有能力和指标

已有能力矩阵见 `artifacts/v171_phase0/existing_capabilities.md`。主要结论是 Apple Health ZIP 流式导入、版本化训练目录、逐动作历史、MetricResult、周期报告、SourceLibrary/TheoryLibrary、权限拒答均有代码入口。肌群映射、Outcome Domain、整场建议仍是 schema/提案或缺口。

77 项 MetricResult 以及两个观测扩展逐项状态见 `artifacts/v171_phase0/metric_status.csv`。注册和计算入口存在不等于来源绑定、主张/片段绑定、适用性审核、科学审核和检索验证均已完成。本轮未修改任何指标状态。

## 12 份 PDF 身份、内容、去重与许可

完整逐文件记录见 `material_inventory.csv/json`，去重见 `deduplication_matrix.csv`，许可见 `rights_matrix.csv`。12 份文件全部发现，均保留 SHA-256。PDF 全文未复制到仓库。

M01–M10 分别覆盖自我调节、可靠性、1RM、肌肥大、接近力竭、睡眠、睡眠损失、HRV、过度训练和胸大肌 EMG。三本开放教材及 WHO/Army/NIH 等指南是额外资料，不计入 12 份新增论文，使用状态在 `chapter_relevance_matrix.csv` 中单独标记。

M12 关键核验结果如下。

- 正式身份为 Swinton、Schoenfeld、Murphy，Sports Medicine 2024，54:1579–1594，DOI `10.1007/s40279-024-02006-3`。接受日期 2024-02-14，在线发表 2024-04-23。
- 正文研究范围为 295 项研究、535 个训练组、6710 名参与者，数据来自 1962–2018 年，97% 干预不超过 26 周，中位时长约 8 周。
- 五个结局是最大力量、功率、垂直跳、冲刺和变向。模型是 nested four-level Bayesian mixed-effects meta-analysis，并用 ELPD-LOO 比较预测表现。
- 负荷强度与结局领域存在非线性差异。平均每次训练组数是研究层变量，不能转为个人每周每肌群组数或个人进阶阈值。
- 不能用于肌肥大、direct/indirect 折算、个人 1RM/公斤进阶、恢复/睡眠因果或完整耐力处方。
- PDF 声明 CC BY 4.0，但第三方材料需单独核权利。OSM 1–4 未发现。

M11 Pelland 的 DOI 为 `10.1007/s40279-025-02344-w`，研究肌肥大/力量，保留 direct、indirect、total、fractional 原始事实。fractional 0.5 是群体研究模型，不是用户个人生理权重。两篇论文用途差异和边界见 `dose_response_evidence_matrix.csv`。

## 教材、指南、统计方法

`资料/` 中三本教材为 Anatomy & Physiology 2e、Open Textbook of Exercise Physiology、The Physiology of Exercise。它们可作为候选背景教材，章节级适用性、索引和权利仍需逐章核验，未批准全文进入生产知识主张。WHO、Army、NIH 等指南分别记录为额外资料，免费可读不等于商业全文授权。Hopkins 用于可靠性概念，Grgic 仅支持 1RM 特定协议边界。

## SourceLibrary、TheoryLibrary 与 RAG

实际库为 `.local/knowledge/sources.sqlite3` 和 `theories.sqlite3`，代码入口为 `src/healthzip/knowledge/`。历史评测 Gold、holdout、查询形式、候选预算和发布版本必须保持原分母。本轮未重嵌入、未改 RRF、未修改历史 Gold，也未将开发回放当作新质量评测。M12 权限仅限 Outcome Domain 候选解释。完整基线见 `retrieval_baseline_audit.md`。

## 动作—肌群映射

实际种子目录为 46 个动作、93 个参与提案、9 个 display regions。每个动作有稳定 `exercise_id` 和 `definition_version=1`。当前 `display_regions` 是导航区域，`upstream_muscle_tags` 是上游分类，`muscle_participation_proposals` 是待审核提案，`reviewed_anatomy` 才是可冻结正式映射。当前 46 个动作的科学审核均为 `unreviewed`，正式审核映射为 0，不能进行 direct/indirect 定量计数。

胸部首批候选包括杠铃平板卧推、上斜史密斯卧推、蝴蝶机/夹胸等实际目录动作。背部候选包括引体向上、高位下拉、坐姿划船、杠铃划船、单臂哑铃划船等。动作条件字段保留器械、角度、握距、ROM 的已知/未知状态，但未形成已审核肌群映射。完整 46 行见 `muscle_mapping_audit.csv`。

## Training Outcome Domain

当前只有 profile/task 层粗粒度 `training_goal` 和 `outcome_series_id`，尚无独立 session/exercise Outcome Domain、目标历史版本、多目标绑定或科学规则绑定。Muscle Target 与 Hypertrophy/Maximal strength/Power/Jump/Sprint/COD 等 Outcome Domain 尚未分离。审计分类见 `training_outcome_domain_audit.csv`。本轮未新增生产字段，也未根据动作名称推断用户目标。

## 问题 2 长期表现分析

动作级历史可保留动作定义版本、器械实例、负荷口径、原组位、次数、RIR/RPE、ROM、顺序、休息、完成状态和修订快照。跨动作综合仍必须保留各动作独立轨迹，不能把平板卧推、上斜史密斯卧推和蝴蝶机重量相加。direct/indirect/unknown 肌群暴露、动作特异可靠性和竞争性原因解释尚无完整生产合同。无适用误差依据时应输出持续未见明确进步、可能平台期、持续下降或数据不足，而不把 ICC 当作微小变化可信。

## 问题 3+5 整场训练前接口

`training/current.py:190`、`daily_history.py:91`、`daily_decisions.py` 和 `service.py` 目前以单动作实例为核心。`current_advice()` 每次调用捕获自己的 cutoff，已有签发阶段 `before_first_recorded_set/in_training_update`、signature 和并发校验。不存在 session-level advice 编排，也不存在一次 cutoff 读取所有动作、身体和训练历史的统一冻结机制。`display_regions` 不能承担解剖肌群或训练目标语义。接口矩阵见 `analysis_contract_matrix.md`。

## 日报、周报、月报和完整轨迹

日报、周报、月报均有冻结对象、窗口和 source run 读取链路，历史报告不会被新数据重写。当前 UI 历史列表有 `LIMIT 30`，紧凑多周期对象使用 `source[:12]`，周期正文使用 `steps[:3]`、`groups[:12]`、`series[:12]`，详情有 50 行分页。它们是显示层限制，不等于底层存储丢失，但完整轨迹搜索体验仍不充分。逐项位置和建议见 `report_audit.csv`。

## 冲突与阶段前置条件

已登记导航区域与解剖、upstream tags 与定量剂量、Pelland fractional、Swinton 研究层组数、M12 肌肥大误用、可靠性外推、Outcome Domain 混淆、HRV/睡眠公斤调整、动态训练中重算、cutoff 不一致及许可冲突。完整登记见 `conflict_register.md`。Phase 1–4 的可用项、缺口、阻塞、依赖和边界见 `phase_readiness_matrix.csv`。

## Phase 0 完成状态

状态：**PARTIAL**。12 份 PDF 均找到并记录 SHA-256，M12/M11 独立身份和用途边界已核对，仓库和代码审计及全部要求的交付文件已生成并通过格式验证。许可逐组件核验、M12 补充材料、正式肌群映射审核、Outcome Domain 生产合同和 session-level cutoff 仍未完成，因此不能宣称 COMPLETED，Phase 1–3 不应直接进入生产实现。

生产代码、数据库、知识审核状态、历史报告和生产检索配置在本轮保持不变。

## 教材、指南与统计参考状态

三本教材的本地文件与既有交付记录已对照。`Anatomy-amp-Physiology-2e-1790279030.pdf` 是 OSU 2025 adaptation（2070 页），不能把 OpenStax 原版许可直接套用，第三方图像和组件权利仍需逐项核验。`Open-Textbook-of-Exercise-Physiology-1790017139.pdf` 是 2025 v1.0（778 页），既有用途回执覆盖 VO₂max/VO₂peak 定义、气体测量方法和测试方式差异，其余章节只作背景，未自动形成生产主张。`The Physiology of Exercise.pdf` 是 2025 第 3 版（281 页），既有清单记录为 CC BY-NC4.0，当前只作背景和已审查用途的候选来源。教材全文没有复制到本审计工件。

本地指南/手册包括 HHS Physical Activity Guidelines 2nd edition、WHO 2020/2025/2026 资料、Army FM 7-22、ATP 7-22.01、NIH Healthy Sleep、NIH Physical Activity and Your Heart、FDA DHT guidance 及 ACSM 相关文件。它们按官方报告、历史手册、设备/测量指南和研究论文分开登记。历史 NIH 静态热量换算不自动进入当前动态能量解释。各文档的当前发布版本、组件许可、章节绑定和生产用途没有在 Phase 0 全部完成，因此 `rights_matrix.csv` 保持 no/unresolved。

统计参考 `Forecasting: Principles and Practice (3e)`、NRC Missing Data 第 4–5 章和 AHRQ N-of-1 User’s Guide 仅能提供方法背景。它们没有自动升级为 MetricResult、科学规则或个人训练处方，章节/主张绑定在 `chapter_relevance_matrix.csv` 中保持 unresolved。
