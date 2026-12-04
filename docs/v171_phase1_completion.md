# HealthZIP v1.7.1 Phase 1 完成报告

基于 Phase 0 提交 932dc4f，完成 Phase 1 的本体与治理结构增量。实现范围是稳定 Muscle Target、Outcome Domain registry、映射合同、适用条件和审核冻结门禁。没有批量批准 93 个 proposal。

## 状态

**COMPLETED_WITH_GATES**

- 稳定解剖目标注册表：首批胸部和背部范围，14 个稳定 target ID，portion 与父肌肉保持层级关系。
- Outcome Domain 注册表：9 个域，明确 domain_evidence_status、target_source、revision 和有效时间语义。
- 候选映射 dossier：覆盖实际目录 19 个胸背动作、52 条候选记录，全部 unreviewed。
- rights-aware 证据矩阵：M11、M12、M10、Vigotsky、ACSM 和三本教材保持来源、许可和适用性边界。
- 正式审核映射数量：0。生产 direct/indirect 计数保持关闭。

## 门禁

只有显式 reviewer、证据定位、版本、适用条件、权利状态和有效时间齐全的审核记录才能进入 reviewed_anatomy。未审核、条件不匹配、权限 unresolved 或动作 definition version 不匹配的记录必须拒绝冻结或返回 unknown/unresolved。历史冻结记录保留当时 mapping version。

Outcome Domain 不从动作名称、display region、upstream tag 或 Muscle Target 自动推断。未支持域不得触发数值处方。没有 approved mapping 时，后续 Phase 2 必须返回 mapping_not_approved 或 insufficient_coverage。

## 科学边界

Pelland fractional 0.5 仅是群体模型编码。Swinton 平均每次组数是研究层变量，不能转换为个人每周肌群量。M12 不支持肌肥大、direct/indirect 折算或个人 1RM 处方。EMG 仅作急性活动和动作条件背景。

## 工件与验证

完整工件位于 artifacts/v171_phase1。兼容性门禁见 phase1_compatibility_matrix.csv。生产数据库和知识库保持不变。真实人工科学审核、权利核验和正式映射批准仍是后续 gate。

本阶段验证命令及结果如下。

```text
.venv/bin/pytest -q tests/training/test_v171_phase1_governance.py tests/integration/test_v14_anatomy_history.py tests/science/test_contracts_and_strength.py tests/science/test_v14_science.py
222 passed

.venv/bin/ruff check src/healthzip/training/ontology.py src/healthzip/training/mapping_contract.py src/healthzip/training/anatomy.py src/healthzip/training/service.py src/healthzip/training/exchange.py tests/training/test_v171_phase1_governance.py
All checks passed

.venv/bin/pytest -q
2909 passed, 1 failed. The remaining failure is the existing synthetic Apple import sleep-night assertion in `tests/integration/test_import_and_analysis.py`, with no Phase 1 production-code path involved.

.venv/bin/ruff check src app.py tests
All checks passed
```

M12 官方补充文件只下载到临时目录完成一次核对，未进入仓库。文件名为 `40279_2024_2006_MOESM1_ESM.docx`，大小 65,267 bytes，SHA-256 为 `498e1d49e488485fdaa28fc86f4da91ffdcc4f5df7e48d22b547dda972e7eecb`。内容覆盖 Supplementary File 1–4，未因此获得生产 Claim、Rule 或映射权限。
