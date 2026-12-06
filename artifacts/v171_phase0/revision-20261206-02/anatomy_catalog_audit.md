# 动作目录与肌群映射审计

代码切片固定在 `aebe5af9c4469651f4dbdbffe96e5dd479722005`。目录事实来自当前安装的公共目录投影。数据入口只读连接 `.local/healthzip.sqlite3`，使用 `mode=ro&immutable=1` 和 `PRAGMA query_only=ON`。检查时 WAL 为零字节。SQLite 授权器将表读取限制为 `exercise_catalog`、`catalog_presentation` 和 `catalog_snapshot`，筛选 `owner_id='public' AND custom=0`，排除 `external_public_definition_unverified`。当前行套用当前公开展示投影，历史行用原定义。CSV 使用公开的 ID、短名称、分类和状态统计。私人自定义动作、器械、组和报告行未读取。

## 覆盖与身份

| 范围 | 动作 ID | 定义行 | 版本与边界 |
| --- | ---: | ---: | --- |
| 当前公开目录 | 1,004 | 1,004 | 46 个项目种子 v1，958 个 wger 动作 v2 |
| 低版本定义 | 958 | 958 | 每个 wger ID 有一个历史 v1，训练快照保留原定义和测量口径 |
| 公开目录总计 | 1,004 | 1,962 | 活跃与历史版本逐行列在 CSV。前两行有 ID 重合 |
| 现有解剖候选 dossier | 19 | 52 条提案 | Phase 1 仅覆盖 19 个种子动作，全部待审 |
| 正式目录映射 | 0 | 0 | 无审阅人、定位证据和批准快照 |

发布快照为 `wger.e9327e0394fd185d41d4b7f929e166a90730521f78b3c06207883d0a3f302414`。历史镜像 `.local/catalog/catalog.sqlite3` 有相同的 1,004 个当前公开动作，但只保存到其中 123 个 ID 的 v2，并含 8 个额外停用 ID。主表采用正常应用默认的安装库。旧 Phase 0 的 46 行覆盖种子目录，其 93 条提案与当前值一致。

- `display_regions` 用于浏览和搜索分类。当前公开投影在胸部有 93 条、背部有 184 条。项目种子中 20 个 ID 出现在这两个区域，现有 19 个 dossier 所覆盖的种子集合没有新增展示分类里的杠铃罗马尼亚硬拉。区域本身没有单肌或肌肉区段 ID 的语义。
- `upstream_muscle_tags` 属于 wger 的上游标签投影。818 个活跃公开动作的 primary 或 secondary 列表含标签。CSV 保留上游 ID 和短名称，primary/secondary 按原字段呈现。
- `muscle_participation_proposals` 是种子的 93 条待审建议。52 条 dossier 仍标作 `proposal_only`、`unreviewed`、`unresolved`，没有证据定位、审核者和数值权利。
- `reviewed_anatomy` 是目录正式映射字段。当前公开目录 1,004 项及 958 个历史定义均无获批记录。`reviewed_anatomy_snapshot` 是实例的历史快照字段。公开目录覆盖统计无法判定私人历史实例的快照存在性。
- 本体新增 14 个稳定解剖目标和 1 个 unknown 哨兵。包括胸大肌锁骨部与胸肋部、背阔肌、三角肌及三束，并区分 muscle、portion、muscle_group 和 functional_group。没有独立 `region` 类型。目录动作 ID 与 definition version 已独立保存。 [目录导入](../../../src/healthzip/training/catalog_import.py#L311) · [目录 schema](../../../src/healthzip/training/catalog.schema.json#L5) · [本体](../../../src/healthzip/training/muscle_target_registry.json) · [候选映射](../../v171_phase1/candidate_mapping_dossiers.csv)

## 胸背首批范围

| 动作 | 已安装身份 | 目录条件与候选 |
| --- | --- | --- |
| 杠铃平板卧推 | `psa.ex.barbell_bench_press` v1 | barbell，平板为动作文字身份。角度实测、握距/方向和 ROM 协议仍待实例提供。3 条 dossier |
| 上斜史密斯卧推 | `psa.ex.smith_incline_press` v1 | smith，只有名义上斜。具体度数、器械型号、握距、ROM 和负重换算仍须记录。3 条 dossier |
| 蝴蝶机夹胸 | `catalog.wger.71b9da1a-ac07-49c8-8b2d-7179032181fd`（Pec Deck），`catalog.wger.f77b2128-1dfd-4434-923d-31ffe4881100`（Butterfly (Custom)）均有 v1/v2 | 相同中文名对应不同稳定 ID。目录器械类别为 `other`，型号、座椅、腕肘位置、角度和 ROM 未定。相邻 Butterfly 系列保有独立 ID。无 dossier |
| 其他胸部种子 | `dumbbell_incline_press`、`machine_chest_press`、`cable_chest_fly`、`push_up`、`assisted_dip`（`psa.ex.` v1） | 哑铃、固定器械、绳索、自重、辅助器械分别保存。角度、握距、ROM 和设备实例随具体定义记录 |
| 引体向上 | `psa.ex.pull_up`、`psa.ex.assisted_pull_up`、`psa.ex.weighted_pull_up` v1 | 自重、辅助、附加负重分开。握距、握向、辅助档位及 ROM 应绑定实例 |
| 下拉和划船 | `lat_pulldown`、`seated_cable_row`、`barbell_bent_over_row`、`single_arm_dumbbell_row`、`elastic_band_row`（`psa.ex.` v1） | 拉力方向、器械实例、把手、单双侧和 ROM 分开。条件和审阅证据尚待绑定 |
| 其他背部种子 | `cable_face_pull`、`machine_reverse_fly`、`back_extension`、`barbell_conventional_deadlift`、`barbell_romanian_deadlift`（`psa.ex.` v1） | 浏览区域备查。罗马尼亚硬拉未进入现有 19 动作 dossier 集，保有自己的原始种子提案字段和独立身份 |

所有上述动作的公开正式映射计数均为 0。M10 胸部 EMG 可支持急性活动和条件辨识，OSU 肌肉章节可支持解剖实体，Pelland 可为群体剂量整理提供方法背景。三类材料均需在映射审查时按动作、条件、来源定位与权利分别核对。 [章节相关性](chapter_relevance_matrix.csv) · [映射明细](muscle_mapping_audit.csv)

## 冻结与计数的可复用接口

`condition_snapshot` 把器械实例、负荷口径、重复口径、侧别、ROM、settings 和参考协议纳入比较身份，缺信息时给出 `comparability_unknown`。目录 `equipment_type` 和名义动作名称不能填补实例缺值。服务在模板、实例和导入路径向 `freeze_mapping` 传入动作条件，且同一 mapping ID/version 的内容不可在已有实例中改写。 [比较合同](../../../src/healthzip/training/semantics.py#L166) · [实例冻结](../../../src/healthzip/training/service.py#L1114) · [旧版导入](../../../src/healthzip/training/exchange.py#L612)

固定 HEAD 的合成用例复查了四个兼容边界。所有样本为合成映射和组记录。

| 检查 | 固定 HEAD 的行为 | 对后续接口的影响 |
| --- | --- | --- |
| 已到期的单目标映射与新冻结时间 | `freeze_mapping` 检查 `effective_from` 和审核/冻结顺序，新冻结晚于 `effective_to` 的合成记录仍被接收，`mapping_is_countable` 返回 true | 启用计数前须定义有效区间的时间点与撤销语义，区分当时已合法冻结的历史与当前新计算。 [时间门禁](../../../src/healthzip/training/anatomy.py#L64) · [计数门禁](../../../src/healthzip/training/mapping_contract.py#L226) |
| Phase 1 快照进入既有 STR-05/06 | 新格式常规冻结记录有 `reviewer_id` 和单目标角色，旧计算入口要求 `reviewer` 和 direct/indirect 列表，返回 `frozen_mapping_review_or_evidence_incomplete`。旧快照可按组计数且保留来源 ID | Phase 2 须接通版本感知的适配，定义合格完成组、拒绝原因和未知分母，保留旧冻结证据。 [旧读取合同](../../../src/healthzip/science/strength.py#L116) · [STR-05/06](../../../src/healthzip/science/strength.py#L352) |
| 未指定目标和上下文映射 | `unknown` 要求空 target，`count_exposure_sets` 的 unknown target 列表在该输入上为空，结果为 `mapping_not_approved`。函数只接收映射及条件，没有组完成、截止时间或肌群暴露频率输入 | 肌群暴露 API 应分别传递无映射的实际组、映射条件未明组、观察到的 direct/indirect 和 context-only，保留各自计数、日期和缺失原因。 [角色合同](../../../src/healthzip/training/mapping_contract.py#L116) · [计数接口](../../../src/healthzip/training/mapping_contract.py#L239) |
| 计数门禁的输入前置条件 | 计数辅助函数只核对状态、角色和适用性。提供满足这些字段但缺少映射 ID、审阅者、审阅日期和证据引用的合成记录时，`countable_set_count` 返回 1。完整的审阅及冻结校验位于另一入口 | 计数上游先校验冻结版本、审核定位、可用时点和动作条件。输出未满足前置条件的拒绝理由。 [批准校验](../../../src/healthzip/training/mapping_contract.py#L156) · [计数门禁](../../../src/healthzip/training/mapping_contract.py#L226) |

公开目录数据来源为 wger API v2 和 HealthZIP 种子。上游授权边界和快照归属见既有 [目录交付与署名](../../../docs/v14_catalog.md)。
