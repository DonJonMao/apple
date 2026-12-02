# Phase 0 冲突登记（revision-20261203）

本表逐条区分已观察证据和待确认风险。未把未证实风险写成已经发生的 bug。`阻塞` 表示该项会阻止相应阶段进入生产实现，不表示当前代码已经违反该规则。

|编号|实际文件/位置|现状与证据|风险|v1.7.1 要求|建议阶段|阻塞|
|---|---|---|---|---|---|---|
|C01|`src/healthzip/training/exercise_catalog_seed.json`；`catalog.schema.json`|`display_regions` 是导航字段，schema 将 `upstream_muscle_tags.use` 固定为 navigation|导航区域被当成解剖肌群|导航、上游标签和正式审核映射分离|Phase 1|是|
|C02|`exercise_catalog_seed.json`；`anatomy.py`|46 个动作共 93 个 proposal，`reviewed_anatomy` 当前为 null|上游 proposal 被用于定量暴露|只有 reviewed_anatomy 可用于 direct/indirect/unknown 计数|Phase 1|是|
|C03|`anatomy.py:freeze_mapping`|批准快照要求 mapping_id/version/reviewer/reviewed_at/evidence_refs|direct、indirect、unknown 的正式定义尚未审核|保留原始事实和未知，不补造映射|Phase 1|是|
|C04|`dose_response_evidence_matrix.csv` M11|Pelland fractional 0.5 是群体模型编码|被误解为个人固定生理权重|fractional 只保留为研究模型变量|Phase 1/2|是|
|C05|`dose_response_evidence_matrix.csv` M12；Swinton PDF pp. 1–16|平均每次组数是研究层暴露|被转成个人每周每肌群训练量|不得进行该转换|Phase 1/2|是|
|C06|M12正文与证据矩阵|M12 五个结局不含肌肥大|用于肌肥大剂量或恢复因果|仅用于 Outcome Domain/专项性解释|Phase 1|是|
|C07|`docs/v15_method_evidence_and_rights.md`；`docs/v15_rir_preprint_evidence.md`|Hopkins/Grgic 讨论可靠性和 1RM 特定协议|ICC 高被解释成微小变化可信，1RM误差外推工作组、RIR或器械|区分 TE、CV、LoA、系统偏倚并保持协议边界|Phase 2|是|
|C08|`资料/López-Vivancos 2023 — Pectoralis EMG Review.pdf`；`source_claim_candidate_matrix.csv` M10|来源是急性 EMG 综述/Meta-analysis|EMG 被解释为长期肌肥大|只作急性激活和动作条件背景|Phase 1|是|
|C09|M11/M12 evidence matrix|两篇是群体 Meta-regression/Meta-analysis|群体模型被当成个人处方|保留群体适用性限制|Phase 1/2|是|
|C10|M12正文 p. 1580 附近；`dose_response_evidence_matrix.csv`|频率未改善模型预测，不等于频率无用|产品输出频率无效|只记录预测增益边界和定义异质性|Phase 1/2|是|
|C11|`training_outcome_domain_audit.csv`；`src/healthzip/training/current.py`|Muscle Target 和 Outcome Domain 尚无独立 session 合同|动作/肌群名称被当成训练目标|目标必须显式、可版本化、可绑定科学规则|Phase 1/3|是|
|C12|`src/healthzip/ui/basic_profile.py:70`；`ui/recommendation_page.py:48`|用户 profile 只有粗粒度 strength/hypertrophy/general_fitness|肌肥大和最大力量共用进阶语义|分离适应目标与表现目标|Phase 1/3|是|
|C13|`src/healthzip/analytics/health_context.py`；`daily_decisions.py`|HRV/RHR 是观测上下文，未发现正式恢复总分|观察关联被聚合为恢复分数|保留共同出现、个人关联和干预证据层级|Phase 2|是|
|C14|`src/healthzip/training/current.py`；`daily_decisions.py`|当前规则保留睡眠/身体事实和限制，不存在经许可的公斤换算|睡眠被直接变成公斤级训练调整|不得从观察关联生成重量处方|Phase 2/3|是|
|C15|`src/healthzip/analytics/body_metrics.py`；报告工作流|体重/组成是全身事实|被解释为局部肌肉增长|保持全身测量边界|Phase 2|是|
|C16|`src/healthzip/science/semantics.py`；`science/strength.py`|VO₂ 与力量序列有独立 outcome_series 身份|VO₂ 即时决定力量负荷|跨 Outcome Domain 不得自动借用|Phase 1/3|是|
|C17|`src/healthzip/training/current.py:190-206`|`current_advice()` 每次调用捕获 cutoff 并生成单动作建议|训练中隐式动态重算或多动作结果漂移|首个实际组后冻结，session 只捕获一次 cutoff|Phase 3|是|
|C18|`src/healthzip/training/current.py:190`；`daily_history.py:91`|逐动作服务已有 cutoff 参数，但无 session-level orchestration|不同动作调用使用不同 cutoff|统一冻结公共输入和服务签发|Phase 3|是|
|C19|`src/healthzip/workflows/report_objects.py`；`ui/review_page.py`|报告 payload 保存 source identity，UI 有展示截断|内部元数据或截断影响用户正文|正文只暴露必要字段，完整轨迹提供分页/搜索|Phase 4|否|
|C20|`artifacts/v171_phase0/rights_matrix.csv`；M12 PDF pp. 15–16|M12 CC BY 4.0 但第三方材料和 OSM 权利需逐项核对，M11 exclusive licence|未授权来源进入生产用途|许可证 unresolved 时不得批准生产 Claim/Rule|Phase 0/1|是|
