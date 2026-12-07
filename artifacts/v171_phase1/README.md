# HealthZIP v1.7.1 Phase 1 工件

Phase 0 审计基线为 `932dc4f9aedcbda488d285b40da9d9dfe5b0d076`。本轮执行起点及已发布实现见 [targeted delta](targeted_delta.md)。

本目录记录稳定 Muscle Target、Outcome Domain、映射合同、胸背候选、证据用途及许可范围。注册表和 Schema 与 `src/healthzip/training/` 中的版本对应。

状态为 COMPLETED_WITH_GATES。52 个胸背候选记录覆盖实际目录中的 19 个动作，全部保持 unreviewed，正式审核映射为 0。Phase 0 的 93 个 proposal 未被批量批准。没有创建 Claim/Rule，也没有修改数据库。

候选动作的 ID 和版本来自 Phase 0 审计使用的种子目录。`source_muscle_tag` 和 `source_proposed_role` 保留原提案。`participation_role` 记录待审的分类假设。22 条源标签在首批本体中缺少等价的单肌或部位，目标字段留空，参与角色记为 `unknown`。例如肘屈肌群涉及多块肌肉，肩胛回缩肌群涉及菱形肌与斜方肌等。`evidence_refs` 记录给审核者的定位线索和用途限制。证据引用和适用条件仍待逐条审核。

Phase 0 种子目录包含器械坐姿推胸 `psa.ex.machine_chest_press`、绳索夹胸 `psa.ex.cable_chest_fly` 和器械反向飞鸟 `psa.ex.machine_reverse_fly`，三者的定义版本均为 1。正向器械夹胸的两个独立 wger 动作位于公开扩充目录，候选范围限于种子。反向飞鸟的别名“反向蝴蝶机”仍指向反向飞鸟。[公开目录审计](../v171_phase0/revision-20261206-02/anatomy_catalog_audit.md)

M11 与 M12 保持独立。M12 提供五类表现结局的群体研究背景。官方页面所列单个补充 DOCX 实际覆盖 OSM 1–4。论文正文、补件以及补件中改编表的许可分别记录。[证据与许可矩阵](rights_aware_evidence_matrix.csv)
