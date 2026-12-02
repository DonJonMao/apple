# HealthZIP v1.7.1 Phase 0 审计报告（revision-20261203）

审计对象：`/home/sn_maozhifang/apple`
分支：`feat/healthzip-product-redesign`
HEAD：`cbd0fd92164b7d8ef2f065ca3348a550f82ea86e`
设计基线：`cbd0fd92164b7d8ef2f065ca3348a550f82ea86e`
审计状态：**PARTIAL**

## 执行摘要

本 revision 保留并补充已存在的 Phase 0 审计，不修改旧工件。12 份预期 PDF 均在 `资料/` 找到并完成本地标题页/作者/DOI/正文身份核验，均记录页数、字节数和 SHA-256。M11 Pelland 与 M12 Swinton 保持独立。M12 的 295 项研究、535 个训练组、6710 名参与者、五类表现结局、Bayesian mixed-effects/ELPD-LOO、时间范围、短期样本和 OSM 1–4 缺失均已记录。M12 还记录了 Tonal 科学顾问披露和无资助声明。

状态仍为 **PARTIAL**。全部 12 份材料的许可证和第三方组件尚未完成逐 Claim 核验，M12 补充材料缺失，46 个动作的 93 个参与提案没有正式审核映射，Outcome Domain 缺少 session/exercise 合同，现有建议缺少 session 级统一 cutoff 编排。这些问题阻塞后续生产阶段，但不要求本轮修改生产实现。

## 审计工件

本 revision 的完整工件位于 [`artifacts/v171_phase0/revision-20261203/`](../artifacts/v171_phase0/revision-20261203/)。旧版 [`artifacts/v171_phase0/`](../artifacts/v171_phase0/) 和 [`docs/v171_phase0_audit.md`](v171_phase0_audit.md) 保留不变。

- `material_inventory.csv/json` 记录 12 份 PDF 的身份、正文结构化审计、日期区分、SHA、抽取缺陷、许可证和 M12 利益冲突。
- `deduplication_matrix.csv` 保留 M11/M12 独立 DOI 和本地文件去重结论。
- `dose_response_evidence_matrix.csv` 限制 Pelland 为肌肥大/力量群体模型，限制 Swinton 为五类表现 Outcome Domain，禁止互相替代或转成个人剂量。
- `metric_status.csv` 逐项列出 77 项指标及 `OBS-VO2-REPORTED`、`OBS-CYCLE-RECORDS` 两个独立观测扩展。
- `muscle_mapping_audit.csv` 覆盖实际 46 个动作，胸部和背部候选均未批准定量映射。
- `analysis_contract_matrix.md`、`report_audit.csv`、`conflict_register.md` 和 `phase_readiness_matrix.csv` 分别记录问题 2、问题 3+5、报告限制、20 类冲突及 Phase 1–4 阻塞。

## 关键结论

- Apple Health 流式导入、版本化动作目录、逐动作历史、MetricResult、周期报告、SourceLibrary/TheoryLibrary 和权限拒答已有真实代码入口。肌群正式映射、Outcome Domain 会话绑定和 session 建议对象不存在。
- `.local/knowledge/sources.sqlite3` 和 `theories.sqlite3` 以只读连接检查，`PRAGMA query_only=ON`。现有 Source/Version/Span/Retrieval 与 Theory/Claim/Rule/Evidence 表状态保留，未迁移、未重嵌入、未改 Gold、RRF、候选预算或 Release。
- 报告显示层存在 `LIMIT 30`、`[:12]`、`[:3]` 和分页大小限制。底层冻结 payload 仍保留原始轨迹，完整读取和搜索体验需要后续阶段处理。
- 生产代码、生产数据库、知识审核状态、历史报告和生产检索配置均保持不变。

## Phase 0 状态

材料缺失和权限未决使本轮不能标记 COMPLETED。下一阶段必须先解决许可证/第三方组件、M12 OSM 可用性、正式肌群映射、Outcome Domain 目标历史和统一 cutoff 冻结合同。详见 `phase0_completion.json`。
