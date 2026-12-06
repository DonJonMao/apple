# HealthZIP v1.7.1 Phase 0 审计与实施准备

| 字段 | 审计记录 |
| --- | --- |
| 审计日 | 2026-12-06，Asia/Shanghai |
| 仓库与目标分支 | DonJonMao/apple · `feat/healthzip-product-redesign` |
| 实际审计 HEAD | `aebe5af9c4469651f4dbdbffe96e5dd479722005` |
| 设计基线 | `cbd0fd92164b7d8ef2f065ca3348a550f82ea86e` |
| Phase 0 状态 | **PARTIAL** |

## 执行摘要

12 份上传论文已逐份核对身份、SHA-256、正文研究方法和用途。5 份与 SourceLibrary 中已有文献是同一研究，7 份在指定来源目录未发现同研究，已有来源缓存未发现相同文件 SHA。Swinton 的正式补充材料 OSM 1–4 已从出版社端另行取得并核对。2 份论文的文档级一般复用条款仍待确认，组件、渠道与生产用途须另有批准。

当前安装目录覆盖 1,004 个公开动作，共 1,962 条定义版本。46 个项目种子保有 93 条待审提案，Phase 1 为 19 个种子动作建立 52 条候选 dossier。当前目录没有批准的定量映射。Phase 1 已加入解剖和 Outcome Domain 注册表，旧 STR-05/06 的消费合同与新版映射尚未接通，整场训练前签发也缺少统一 cutoff。

覆盖矩阵、权利边界和实施前置条件可在[工件索引](../artifacts/v171_phase0/revision-20261206-02/README.md)逐项核对。

## 仓库与保护范围

开始时本地 HEAD 与目标 GitHub 分支一致，已包含此前的 Phase 0 提交、Phase 1 治理结构及计数测试提交。本轮开始时主工作区已有 24 个暂存路径，其中 1 个路径另有未暂存修改。代码证据和 pytest 使用起始 HEAD 的隔离副本。旧审计、原有未跟踪草稿和 Phase 1 编辑保留在原路径，本次交付使用独立修订目录。单独命名的《HealthZIP v1.7.1 增量升级设计文档》在仓库和指定资料路径中未找到，执行依据采用本次 Phase 0 DOCX、历史设计基线、实际代码和现有验收记录。 [仓库状态](../artifacts/v171_phase0/revision-20261206-02/repository_state.json) · [保护清单](../artifacts/v171_phase0/revision-20261206-02/protected_files.json)

Apple Health ZIP 流式导入、身体记录修订、MetricResult、逐动作训练历史、日常逐组建议、身体与训练对齐、周期冻结，以及证据检索与权限拒绝均有现有实现。肌群暴露、训练目标绑定、全场训练签发的能力和限制分别列在矩阵。 [已有能力](../artifacts/v171_phase0/revision-20261206-02/existing_capabilities.md)

## 新增论文与剂量证据

上传件的 12 个 SHA 唯一。M03 Grgic、M06 Walsh、M07 Craven 和 M08 Carter 有同研究的既有全文格式或受限组件，M11 Pelland 只有同研究的摘要和元数据版本。M08 上传的是作者接受稿，正式期刊是 *American Journal of Physiology–Heart and Circulatory Physiology*。M11 的 DOI 年份和在线年份为 2025，卷期年为 2026。纸面声明、正式记录、勘误核查和可访问性独立列出。 [材料与身份](../artifacts/v171_phase0/revision-20261206-02/material_inventory.csv) · [去重](../artifacts/v171_phase0/revision-20261206-02/deduplication_matrix.csv) · [权利](../artifacts/v171_phase0/revision-20261206-02/rights_matrix.csv)

| 研究 | 可用的候选解释 | 外推边界 |
| --- | --- | --- |
| Pelland，DOI `10.1007/s40279-025-02344-w` | 每周训练量与频率对肌肥大和力量的群体剂量关系。比较 direct-only、fractional 和 total 编码 | 0.5 属于研究编码。产品应保留直接、间接和未知原始组事实 |
| Swinton，DOI `10.1007/s40279-024-02006-3` | 295 项研究、535 个训练组、6,710 名参与者。按最大力量、功率、垂直跳、冲刺和变向解释负荷强度、每次训练组数与干预时长的关联 | 研究级平均每次组数与个人每周肌群组数口径不同。结果限于研究协议、观察期限和五个表现结局 |

Swinton 样本来自 1962–2018 年，97% 的数据来自不超过 26 周的干预，中位干预时长约 8 周。四层 Bayesian 混合效应模型用 ELPD-LOO 比较。最大力量的较高负荷有更大效果，约 70% 1RM 以上增益趋缓。垂直跳较低负荷有利，功率随动作与负荷呈非线性，冲刺有专项转移限制，变向证据较少且曲线不确定。训练频率等变量未改善该数据集的模型预测，剂量定义和测量存在异质性。纳入未要求对照组，未正式评估偏倚及证据确定性。论文支持结局和协议匹配，肌肥大、个人公斤进阶和耐力专项处方需要独立研究。OSM 2 的改编内容须单独审核复用权。 [Swinton 深审](../artifacts/v171_phase0/revision-20261206-02/swinton_m12_audit.md) · [剂量证据](../artifacts/v171_phase0/revision-20261206-02/dose_response_evidence_matrix.csv) · [候选用途](../artifacts/v171_phase0/revision-20261206-02/source_claim_candidate_matrix.csv)

## 教材、指南与统计方法

- Biga 等 OSU 2025 改编版 *Anatomy & Physiology 2e* 的肌肉组织与肌肉系统章节可用于解剖和动作功能审核。改编版和第三方图像按各自声明核定，当前未发现获批的动作映射使用。
- MacIntosh 2025 v1.0 已有 VO₂max／VO₂peak 定义、气体测量和测试方式差异的受限证据回执。受限范围由当前证据与许可执行。其他章节按背景用途逐项排查。
- Lanphere 2025 第三版可提供神经肌肉、代谢、循环、疲劳和适应背景。当前未核到这些章节获批的训练决策用途，其 CC BY-NC 4.0 许可应按具体用途执行。

ACSM、HHS、WHO、Army、FDA 和 NIH 资料的版本类型、章段、绑定与许可分别登记。NIH 旧静态热量换算保留历史身份。FPP3、NRC 缺失数据和 AHRQ N-of-1 属于统计方法来源，其章节用途与生产规则分开记录。 [教材、指南及统计方法](../artifacts/v171_phase0/revision-20261206-02/chapter_relevance_matrix.csv)

## 科学知识库与 RAG

只读核验的 SourceLibrary 包含 158 个来源、405 个版本、409,389 个 Span。TheoryLibrary 有 127 个 Claim 版本，其中 117 个标为 AI 辅助审核通过，独立专家审核记录为 0。原 77 项指标中，24 项采用确定性方法无需检索，33 项有精确审核绑定，20 项暂无对应绑定。按当前类型、领域与许可静态检查，本地非商业覆盖齐备 27 项，6 项部分覆盖。两项独立观测都通过限定上下文本地回放。周期记录通过商业范围检索，VO₂ 原有证据受许可拒绝。

历史 Recall@K、Claim coverage、完整合同及拒答以各自冻结分母为准。79 条空输入结果通过计算合同校验。当前成员和报告使用的冻结发布回放均有 24 项无需检索、55 项证据不足。另以明确的合成上下文验证 VO₂、周期和直接 RIR 的受限证据路径。新独立 Gold 分母为 0。 [检索基线](../artifacts/v171_phase0/revision-20261206-02/retrieval_baseline_audit.md) · [逐指标矩阵](../artifacts/v171_phase0/revision-20261206-02/metric_status.csv)

## 动作、训练目标与问题 2

当前目录的胸部 93 项、背部 184 项是浏览分类。平板卧推、上斜史密斯、引体向上、下拉及各划船变式有独立稳定 ID。两个公开动作使用同一“蝴蝶机夹胸”中文名，各自有 v1/v2。实际器械、握距、角度和 ROM 需要实例证据。映射可以审核和冻结，当前公开目录中获批数为 0。稳定本体为 14 个解剖目标和 1 个未知哨兵。 [动作映射与胸背清单](../artifacts/v171_phase0/revision-20261206-02/anatomy_catalog_audit.md)

九类 Outcome Domain 有注册表、来源和版本验证，已有 profile 目标也有修订历史。session、动作实例、组、规则和报告缺少显式多目标绑定。现有结构可以表示目标语义，实际训练决策仍使用原工作流任务、目标与应用规则。 [目标矩阵](../artifacts/v171_phase0/revision-20261206-02/training_outcome_domain_audit.csv)

问题 2 可复用动作级历史、测量条件、原组位、身体观测和修订。需要接通新旧映射及完成组资格，保留直接、间接、未知的暴露分母和按场次/日期去重的频率。长期综合应先保留各动作的独立轨迹，再汇总方向一致或分化。协议特异的典型误差、CV、LoA、系统偏差和可靠性仍缺产品绑定，ICC 或 1RM 重测误差不能直接替代普通工作组的阈值。身体和表现的时间有序配对只能在相应样本和设计内解释。 [问题 2 接口](../artifacts/v171_phase0/revision-20261206-02/analysis_contract_matrix.md)

## 问题 3+5 与报告

现有建议以单动作实例签发，各自捕获 cutoff。已有逐组规则、范围拒绝、修订签名和部分开始状态判定，并支持训练中显式更新未开始的组。本场一次截止时间、共享事实、动作顺序与目标冻结、全场原子签发和首个实际组后冻结边界需要在场次编排落实。 [问题 3+5 接口](../artifacts/v171_phase0/revision-20261206-02/analysis_contract_matrix.md)

周期报告分别保存周和月，逐日事实嵌在周期内，当前没有独立日报保存对象。月报从对应窗口底层事实重算。冻结报告提供结论、详情与完整轨迹，已有分类、名称搜索、点位定位和每页 50 条明细。正文摘要有 `[:12]` 等投影限制，冻结报告列表仅显示最近 30 份。旧冻结对象原样可读，当前阅读权限会影响证据解释。 [报告限制与读取边界](../artifacts/v171_phase0/revision-20261206-02/report_audit.csv)

## 阶段门禁与未解决问题

| 阶段 | 可用基础与仍需满足的条件 |
| --- | --- |
| Phase 1 | 本体与治理代码已交付。专家审核、来源组件权利、逐动作条件与映射有效期是批准前置条件。新旧映射接入前，仍须补全计数资格与载入门禁 |
| Phase 2 | 可沿用动作轨迹和身体事实。待合法映射、实际完成组暴露合同、跨动作表现综合与协议适用的可靠性 |
| Phase 3 | 可沿用单动作规则与事实。待显式多目标和单一 cutoff，统一签发并在首实际组后保留同一场次快照 |
| Phase 4 | 可沿用周期冻结和完整轨迹入口。待 Phase 2/3 产物贯通并扩展已存报告分页与筛选 |

本轮完成指定资料及接口审计。两份来源的一般复用权、部分候选组件权及独立检索验证仍未齐备，另行命名的设计文档在核查路径中不可用。Phase 0 标为 **PARTIAL**。 [科学与产品冲突](../artifacts/v171_phase0/revision-20261206-02/conflict_register.md) · [阶段矩阵](../artifacts/v171_phase0/revision-20261206-02/phase_readiness_matrix.csv)

## 交付验证

23 个交付文件通过 CSV、JSON、Markdown 路径和代码行号核验。Ruff 通过。固定 HEAD 的 2,910 项测试分 10 组在隔离副本中全部执行，2,909 项通过，1 项复现既有的合成 Apple 导入睡眠历史断言失败。保护清单所覆生产数据库、知识缓存和原始资料的文件元数据一致。此次提交只含新增 Phase 0 工件。 [完成记录](../artifacts/v171_phase0/revision-20261206-02/phase0_completion.json) · [失败断言](../tests/integration/test_import_and_analysis.py#L27) · [保护清单](../artifacts/v171_phase0/revision-20261206-02/protected_files.json)
