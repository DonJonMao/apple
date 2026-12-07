# HealthZIP v1.7.1 Phase 1 交付报告

执行分支为 `feat/healthzip-product-redesign`，审计基线为 `932dc4f9aedcbda488d285b40da9d9dfe5b0d076`。本次以远端同分支的 `bd421483b76543a77b414b4b902107d7a24bbfd7` 为起点，接续工作区已有的 Phase 1 改动。交付状态为 **COMPLETED_WITH_GATES**，`approved_mapping_count=0`。46 个种子动作、93 条源提案和已提交的 Phase 0 工件沿用原版本。

## 解剖目标与参与关系

- `training/muscle_target_registry.json` 登记 11 个稳定解剖目标。胸大肌锁骨部、胸肋部和三角肌各部位有父层级。注册表 1.1 保留四个旧肌群或哨兵 ID 供历史读取。新映射使用活动解剖 ID，导航区域、动作模式和上游功能分类各自保留原语义。
- [胸背候选档案](../artifacts/v171_phase1/candidate_mapping_dossiers.csv) 覆盖 19 个种子动作及 52 条待审提案。22 条线索缺少对应的稳定解剖实体，正式目标栏留空，参与角色标为 `unknown`。各行保留原提案角色和条件核查线索。正向蝴蝶机夹胸的两条真实目录记录来自 wger 扩充目录。本轮档案采用 Phase 0 的种子范围。
- `training/mapping_contract.schema.json` 和 `mapping_contract.py` 定义版本、证据引用、角色、许可和适用条件。候选可保留未知条件。冻结校验实际器械、ROM 和映射声明的角度、握法等条件。条件不匹配时返回 `unknown`，缺失或未经确认时返回 `unresolved`。
- `AnatomyReview(TrainingService(repo))` 通过原有 `training_event` 登记候选、审核结果和撤销。批准须提供基线修订号、审核人、审核时间、许可使用范围以及 SourceLibrary 已核权的原文版本和片段。数值暴露角色拒绝仅有急性 EMG 或目录提案的证据。复用事件事务处理并发、重复提交和可见时间。通过审核的事实快照保留审核事件 ID 及原冻结时间。批准内容改变时须新建映射版本。
- `TrainingService.add_exercise` 对显式指定的新合同映射使用同一用户账本中的批准版本。模板和复制场次按新场次实际条件和有效状态检查。JSON、CSV 历史导入及冻结报告保留原映射版本。新版 CSV 保存原组可见时间用于校验，导入事件使用本地可见时间。恢复的历史快照本身不提供新场次审核权限。同一动作可冻结多条参与关系，实际完成组仍以原组身份计量。现有 STR-05/06 继续读取显式 v1.4 快照。Phase 1 参与关系的定量计算留待 Phase 2。

## Outcome Domain 与进阶门禁

`training/outcome_domain_registry.json` 登记 9 个域。场次、动作计划和版本化模板分别保存 `outcome_selection` 与 `muscle_target_ids`。显式目标保存来源、修订和半开有效区间，已有事件账本提供可见时间。动作计划可以覆盖场次默认目标，历史回放使用当时可见的修订。结局域通过显式声明选定。

最大力量可以进入现有 STR-25/26 的适用性及规则权限检查，仍须匹配用户目标、记录及器械条件。肌肥大、功率、跳跃、冲刺和变向登记为研究背景，局部肌耐力和心肺耐力登记为尚无本阶段规则支持。显式目标越界、未生效或过期时，日常及专项链路保留事实并拒绝数值建议。未提供新合同字段的旧计划沿用原有权限检查。

## 证据及尚待满足的门禁

- M11 Pelland 的周量和频率属于肌肥大与力量增长的群体模型。0.5 是模型对间接组的编码，生产个人权重仍无授权。M12 Swinton 的研究层变量是每次平均组数与负荷等，五类表现结局的候选说明单独登记。M12 不涉及肌肥大或直接、间接组折算。
- M10 与 Vigotsky 仅支持急性肌电及其解释限制。胸大肌锁骨部的角度条件仍需核实，长期肥大结论需纵向证据。ACSM 群体证据、Biga、MacIntosh 和 Lanphere 的用途记录见 [证据许可矩阵](../artifacts/v171_phase1/rights_aware_evidence_matrix.csv)。
- 已有核查确认 Springer 官方单个 `40279_2024_2006_MOESM1_ESM.docx` 为 65,267 字节，SHA-256 为 `498e1d49e488485fdaa28fc86f4da91ffdcc4f5df7e48d22b547dda972e7eecb`，内容覆盖 OSM 1–4。OSM 2 的改编表及补件用途许可待核。仓库保存元数据回执。[Springer 文章页](https://link.springer.com/article/10.1007/s40279-024-02006-3) · [补件核查回执](../artifacts/v171_phase0/revision-20261206-02/swinton_m12_audit.md#官方补充材料)
- 正式批准仍需要实际审核者、适用条件和逐片段权利确认，专业资质由本地人工审核流程核实。Phase 2 可开发基于审核快照的计算，但当前真实覆盖为零时必须返回 `mapping_not_approved` 或 `insufficient_coverage`。合成测试只证明软件门禁和兼容性。

## 改动与验证

完整 Phase 1 实现路径及本次提交的改动文件见 [交付清单](../artifacts/v171_phase1/phase1_completion.json)。测试和工件的对应关系见 [门禁验证矩阵](../artifacts/v171_phase1/phase1_compatibility_matrix.csv)。

- Phase 1 与相邻回归 335 项通过，覆盖双格式冻结恢复、目录导入、场次目标及来源许可门禁。
- 全量收集并执行 2,944 项，2,943 项通过，1 项复现基线失败。命令为 `NO_PROXY=127.0.0.1,localhost,::1 no_proxy=127.0.0.1,localhost,::1 python -m pytest -q --tb=short`，按测试文件在 12 个独立源码快照中运行，每组使用独立 `--basetemp`。代理例外只作用于测试使用的本机回环地址。
- 远端基线 `bd42148` 单独运行 `python -m pytest -q --tb=short tests/integration/test_import_and_analysis.py`，得到 2 项通过和 1 项失败。失败断言位于该文件第 27 行，合成导入未返回历史睡眠夜间记录。
- `ruff check --no-cache src app.py tests` 与 `git diff --check` 已通过。
- 数据库测试使用隔离 SQLite。提交前复核了本地数据库、PDF 和原有未跟踪文件的大小与修改时间。真实健康库、知识库、缓存、用户资料和历史报告均保留在原位置。本次提交包含 27 个 Phase 1 源码、测试及交付文件，原有未跟踪资料留在工作区。

专项测试命令

```bash
.venv/bin/pytest -q \
  tests/training/test_v171_phase1_governance.py \
  tests/integration/test_v171_outcome_goals.py \
  tests/knowledge/test_v171_phase1_source_rights.py \
  tests/integration/test_v14_anatomy_history.py \
  tests/training/test_v14_catalog.py \
  tests/science/test_v14_science.py \
  tests/science/test_contracts_and_strength.py \
  tests/integration/test_analysis_advice_time.py \
  tests/training/test_exchange.py \
  tests/integration/test_daily_advice_contract.py \
  tests/integration/test_v14_rest_discussion.py
```
