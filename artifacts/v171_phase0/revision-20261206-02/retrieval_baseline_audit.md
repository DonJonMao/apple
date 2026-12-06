# 科学知识库与检索基线

审计代码为 `aebe5af9c4469651f4dbdbffe96e5dd479722005`。本地库快照读取日期为 2026-12-06，以当时可见 schema 和已提交的 SQLite 状态为准。既有指标矩阵按历史版本保留，本轮的 [77 项指标及两项扩展逐项矩阵](metric_status.csv) 记录本地库与当前代码的直接核对。

## SourceLibrary 与 TheoryLibrary

两库读取均使用 SQLite URI `mode=ro&immutable=1` 和 `PRAGMA query_only=ON`。读取时未发现对应的 WAL、SHM 或 journal 文件。两连接查询写入计数均为 0。审计仅输出聚合数据、公开知识对象标识和固定错误类别。私人健康库、模型密钥、原文、向量和原始回执都留在本地。

|库|实际表与计数|权限边界|
|---|---|---|
|SourceLibrary，`.local/knowledge/sources.sqlite3`|19 表，158 个 `source`，405 个 `version`，409,389 个 `span`。124 个 Source 有全文类型版本，100 个有身份已匹配的全文类型版本。13 个 Source 无 Version，另 2 个只有元数据。|全文类型和身份匹配是前置条件。组件许可、版本弃用、生命周期和审核决定当前可用范围。|
|索引及回执|405,901 条原始 `retrieval_unit` 均标为 provisional。排除被取代的解析版本后，71,365 个单元可连接到当前解析。136 条精确领域审核覆盖 133 个 Span。45,310 个向量缓存项中，45,293 个为文档、17 个为查询。10 条 index release 中 8 条为指标检索 manifest。1,050 条历史检索回执，较 12 月 3 日审计记录多 24 条。|文档向量按模型和输入哈希缓存。指标组要求 exact reviewed span 及其当前领域审核。最新 24 次写入属于 `metric-hybrid-1.6.2` 的 W1/W2/W4，各 8 次，合计支持 12、证据不足 12，均使用 `reviewed_metric` 的 current membership。|
|TheoryLibrary，`.local/knowledge/theories.sqlite3`|11 表，20 个 Theory 版本（9 draft、11 needs_review），2 条 theory release。127 个 Claim 版本（117 verified、7 needs_review、3 revoked），117 个 verified 均为 AI 辅助审核且独立专家标记为 false。97 个 ApplicationRule 版本（55 active、4 draft、38 superseded），15 条 core release，505 条领域标注（53 content_checked、452 provisional），470 条知识边。|55 个 active 规则含 46 个来源解释、4 个候选（1 plan、3 trial）及 5 个描述、报告和随访规则。候选资格由独立规则服务按精确主张、适用性和规则条件判定。|

公开知识服务模型将 Source/Version/Span 与 Theory/Claim/Rule 分库。Component rights 优先使用 Span 自己的许可，缺省才使用 Version 权限。Resolve、生命周期、解析替代、内容哈希和精确应用关系共同决定证据资格。数据库里有领域标签或向量的片段仍可能只有背景阅读资格。历史 NIH 静态能量规则受 `historical_energy_rules` 条件限定。 [存储与可用性](../../../src/healthzip/knowledge/store.py#L214) · [Claim 与候选规则](../../../src/healthzip/knowledge/core.py#L190) · [用途权限](../../../src/healthzip/knowledge/rights.py#L47) · [领域审核覆盖](../../../src/healthzip/knowledge/vector_index.py#L152)

1,050 条本地历史回执的 `payload_json.status` 汇总为支持 284 和证据不足 766。按原 77 项与两项观测扩展的 ID 筛选，共有支持 13、证据不足 270，支持涉及 10 个不同 ID。当前 `metric-hybrid-1.6.2` 的 24 条既存回执全部属于 W1、W2、W4 公开问题，使用当前成员。本轮对 79 项的只读回放单独列于 CSV，未写入历史回执表。

## 指标覆盖与运行权限

原 77 项保存在 `science/metrics.json`。两项扩展 `OBS-VO2-REPORTED`、`OBS-CYCLE-RECORDS` 单独注册和计算，使用同一 MetricResult 合同。固定窗口的空合成输入产生了 79 个通过 schema 验证的结果。计算可用指入口接受对应输入并产出合同结果，实际结果允许为空或缺项。STR-05/06 的历史已审快照可作为计算输入，Phase 1 的新映射合同与旧消费者的接入缺口见 [动作映射审计](muscle_mapping_audit.csv)。固定代码的相关 pytest 共 175 项通过。 [指标定义](../../../src/healthzip/science/contracts.py#L51) · [原指标计算](../../../src/healthzip/science/engine.py#L427) · [独立观测](../../../src/healthzip/science/observations.py#L34)

|口径|有来源/主张/精确片段及应用审核|本地非商业静态齐备／部分／无|商业静态齐备／部分／无|无需 RAG|
|---|---:|---:|---:|---:|
|77 项原指标|33|27 / 6 / 20|13 / 17 / 23|24|
|两项观测扩展|2|2 / 0 / 0|1 / 0 / 1|0|

静态筛选先按当前 profile 版本连接 Metric → 证据边 → Claim 和 SourceVersion/Span，分别核对精确哈希、当前 Claim/内容状态、应用审核、已审领域标注、组件许可，再聚合必要类型和领域。匹配冻结索引的列表记录历史边成员关系。它需结合冻结 Claim/Span、当前权限、上下文、冲突和 K 预算，才形成运行资格。原 77 项的 33 个已绑定指标各有至少一个当前 verified Claim 及冻结索引边记录。历史矩阵 4 的本地静态齐备分母为 28/77，当前口径 27/77。差异具体为 STR-18 欠 `measurement_uncertainty`，STATE-SLEEP-MAIN 欠 `measurement_protocol`，STATE-RHR 已新增静态类型/领域覆盖。在该 RHR 样本的空上下文回放中仍拒绝完整解释，当前库关于 RHR 的已存 75 条回执均为 `insufficient_evidence`。既存回执是调用次数，可能跨任务参数、版本和表达重复。 [历史矩阵 4](../../v15/knowledge/evidence-coverage-matrix-4.json) · [当前方法证据类型](../../../src/healthzip/knowledge/domains.py#L28) · [指标审核绑定](../../../src/healthzip/knowledge/metric_retrieval.py#L406)

当前 `metric-hybrid-1.6.2` 的 API 默认 `all`。显式指标依据 UI 默认本地词项加 `reviewed_metric`，使用当前成员。固定工作流报告在调用未指定来源发布时选择最近带范围版本的索引发布，本库为 `health-comparison-reviewed-20261122`（69,654 个 Span、88 个 Claim 引用），复用发布身份执行本地词项检索。公开话题入口也限定已审用途和对应主题。检索最后再检查引用可用性和精确绑定，综合证据类型、领域、条件与已显式登记冲突，满足时才授 `source_explanation`。数值候选从未由检索返回。 [指标页面](../../../src/healthzip/ui/metric_evidence.py#L21) · [当前 UI 调用](../../../src/healthzip/ui/health_explanation.py#L151) · [报告发布选择](../../../src/healthzip/workflows/evidence.py#L30) · [公共话题查询](../../../src/healthzip/knowledge/topics.py#L335) · [运行时筛选](../../../src/healthzip/knowledge/metric_retrieval.py#L746) · [产品解释入口](../../../src/healthzip/knowledge/product.py#L53)

逐项复核冻结成员时，同时检查精确应用边、对应版本 Claim 及该 Claim 的全部 Span。报告当前选中的发布包含原 77 项中 33 项与两项扩展各至少一组当前通过 Claim/来源验证的成员。CSV 的 `matching_frozen_index_release_ids` 为单独的边 ID 历史线索，`frozen_release_full_member_refs` 对应上述三类对象的同版匹配，`frozen_release_versioned_scope_member_refs` 进一步要求相应范围版本及观测配置标识。运行时还执行发布配置哈希、当前权限、适用性、依赖和预算检查。当前报告发布 manifest 的实算 SHA-256 与库存记录均为 `2f6310498a90c357f866834c2f0d65316f21ee249b963434122519bf41dab499`。 [发布完整性检查](../../../src/healthzip/knowledge/metric_retrieval.py#L115)

### 本轮只读回放

对 79 个空合成结果调用固定提交中的内部生产检索计算，参数为 `explain_metric`、`lexical`、`reviewed_metric`、K=6、当前成员、空上下文。库连接只读，进程内跳过 schema 初始化、持久审计日志和外层入口缓存，候选过滤、词项排名、已审 Claim 组检查及权限逻辑沿用实际代码。无网络调用、无新增 Gold。24 项按确定性计算跳过。其余 55 项都返回证据不足，33 项仍匹配部分已审主张，22 项无完整可用组。缺少任务上下文属于本次用例的已知条件，拒答结果不能作为有适用协议的真实使用结论。逐项具体限制和证据缺口类型见 [指标矩阵](metric_status.csv)。

同一批 79 项另按报告的冻结发布、英文固定表达及本地词项 K=6 重放检索。和当前成员路径逐项得到相同状态、匹配 Claim 数与限制。报告编排会跳过空指标，本轮直接向底层检索传入空合成结果，以核对冻结、适用和拒答合同。CSV 的 `report_frozen_scope_replay_*` 记录底层返回。

以下六条合成上下文检查分别走当前成员和报告选中的冻结成员，两种方式的状态、Claim 与 Span 数相同。两项观测用来触发证据解释服务，用户观察结果保持空。RIR 用固定合成组记录形成实际 MetricResult。

|用例|实际检索结果|可用权限|
|---|---|---|
|来源报告 VO₂，明确上下文，本地非商业|2 Claim、5 Span，`evidence_context_supported`。|解释气体实测与设备估计的方法及误差边界。|
|来源报告 VO₂，同一合成上下文，商业|0 Claim、0 Span，`insufficient_evidence`。|两组现有证据的非商业限制触发。|
|周期来源记录，明确上下文，本地非商业|2 Claim、6 Span，`evidence_context_supported`。|解释记录类别及日志局限。|
|周期来源记录，同一合成上下文，商业|2 Claim、6 Span，`evidence_context_supported`。|现有 AWHS CC BY 的已审用途。|
|STR-10 直接自报 RIR|2 Claim、6 Span，`evidence_context_supported`。|测量定义与证据局限。|
|STR-10 从 RPE 换算，调用者断言为直接 RIR|1 Claim、3 Span，`insufficient_evidence`。|仅匹配既有一般范围限制。缺测量定义和方法假设，断言被实际结果派生条件覆盖。|

VO₂ 既有窄用途由 E7 与 MacIntosh 的 2 条 Claim 支撑。历史全域生产实跑曾把 E7 的直接比较片段由 dense 第 1 排到 RRF 第 36，教材最好第 140，均无锚点进入当时前 20 候选。随后已审指标范围在 `v15-reviewed-metric-scope-1` 的真实服务开发回放命中 VO₂ 5 段和周期 6 段，保留原失败回执。这里的空上下文拒绝与明确上下文匹配同时说明绑定和适用信息各自的作用。 [早期排序遗漏](../../v15/retrieval/vo2-anchor-diagnostic-1.json) · [限定范围历史集成](../../v15/retrieval/reviewed-metric-scope-integration-1.json) · [观测审核与限制](../../../docs/v15_source_observations.md)

RIR 的 S4 证据为 2021 作者预印本 DOI `10.31236/osf.io/x256f`，关联 2022 正式版 DOI `10.1007/s40279-021-01559-x`，后者正文未取得。STR-10/14 的两条额外主张只适用直接、有限、非负精确 RIR，覆盖其定义与研究方法局限。前印本局部六段有精确审核，12 次既有开发探针和两次有限语义阅读的新增独立质量分母为 0。新上传 M01 或 M05 不能直接替代 S4，亦不能扩展到个人校正或公斤进阶。 [RIR 版本和历史实测](../../../docs/v15_rir_preprint_evidence.md) · [当前实际结果门禁](../../../src/healthzip/knowledge/metric_retrieval.py#L26)

## 历史评测身份与分母

|原评测身份|独立分母和关键结果|审计界限|
|---|---|---|
|v1.3 visible development 和固定来源家族 holdout|登记文件为 30 题和 8 题，历史 v1.5 架构交接另记过去一次扩展开发 14/67 充分组、来源家族留出 0/8。|设置版本、语料和历史阶段分别报告。 [开发集](../../../src/healthzip/knowledge/data/rag_eval_cases.json) · [来源家族留出](../../../src/healthzip/knowledge/data/rag_holdout.json) · [交接](../../../docs/v15_knowledge_architecture_audit.md#历史评测与保护)|
|v1.4 新表达独立 AI 语义评审|第七批固定代码 `68747b207a376ebcf385f18b9da223beb97568e1` 和 `core-gradual-progression-explanations-1.4.13`，四来源族、16 题/52 点，原评为 7 通过、5 部分、4 失败，32/52 获实质支持。同题开发后 16/16、52/52 单列。|语义充分性以逐点评审为准。各批有独立冻结分母。 [独立回执](../../v14/knowledge/independent-round7-report.md) · [其余批次及回放](../../../docs/v14_knowledge.md)|
|v1.5 Gold-1 与 Gold-2|Gold-1 18 题。扩展 Gold-2 21 题、14 指标，15 排名盲标、1 已暴露开发诊断、5 确定性权限探针。冻结文件实算 SHA256 `4c2f93fa5b2648bd42c4a5fae25c516a8ee69273a9c449aaddbc671c84ec0311`，与回执一致。代码 `94568c56f32dc2de26508fbb34e60a8d3a04a069`，`v15-benchmark-corpus-2`。6 方法 × 21 题，原排名盲标 E/A_filtered Recall@6 为 35.33%/23.44%，主张覆盖 14.44%/16.67%（各 n=15）。全题最小合同 1/21，预期可答中的成功 1/14，正确拒答或跳过 7/7，17 个有主张题中完整 Gold 主张覆盖 0/17。|E 中 19 题标为降级。排名盲标与精排使用同一 AI 服务。 [Gold-1](../../v15/retrieval/benchmark-gold-1.json) · [Gold-2 冻结](../../v15/retrieval/benchmark-gold-2-freeze.json) · [原评测](../../../docs/v15_evaluation.md)|
|1.5.1 同一 Gold-2 的开发回放|原 15 盲标子集 E/A_filtered Recall@6 为 85.33%/53.11%，主张覆盖 72.22%/42.78%。全 21 题最小合同 5/21，预期可答成功 5/14，正确拒答或跳过 7/7。|已暴露开发集合，新增独立分母 0。 [开发回放](../../../docs/v15_development_replay_1_5_1.md)|
|1.5.4 Gold-3|冻结 `v15-query-forms-corpus-1`，5 个前瞻新指标任务 + 3 旧权限探针，三种表达 × 8 案例 × 6 方法共 144 次入口调用。E 中文/英文/中文同义 Recall@6 为 25%/25%/37.5%，每种有 Gold 分母 4。同过滤词项为 0%/25%/0%。两道预期可答的新任务三表达均拒绝。|三表达共享题意，独立新来源家族 0。 [Gold-3 冻结](../../v15/retrieval/benchmark-gold-3-freeze.json) · [分表达评测](../../../docs/v15_query_forms_evaluation.md)|
|1.5.6 Gold-4|一个新来源家族 Quer RHR，41 个正文单元、11 个 Gold span。全域 E 中文/英文/中文同义 0/11、1/11、3/11。`reviewed_metric` 三表达 0/11，因当时新来源无精确应用审核。K=6 理论上限 6/11。两范围 × 三表达 × 六方法＝36 次入口调用。预期证据不足维持，Claim Coverage 分母为 0。|一个已知指标的新来源任务，禁止将同一任务的重复调用计作独立正确拒答。 [Gold-4 冻结](../../v15/retrieval/benchmark-gold-4-freeze.json) · [成对范围实测](../../../docs/v15_scoped_prospective_evaluation.md)|
|前瞻指标资料复核，拟议 Gold-5|29 项任务、19 个来源家族、21 个版本、1,847 个精确 Span、1,675 个近重合组。后续人工规则下的 AI 辅助复核得到 496 个有有限组成依据的 2/3 级格；首轮一致性质检失败的记录保留。|合格 Gold 未冻结，计划的 1,044 次范围/表达比较和 26 次产品检查均未执行，新增独立检索分母 0。 [任务与质检](../../../docs/v15_prospective_metric_census.md) · [复核回执](../../v15/retrieval/prospective-census-direct-original-review-closeout-6-4.json)|
|2026-11-22 公开产品话题回执|57 个身体字段及 W1–W8/E，共 66 个问题有受限来源说明。56 个有官方定义链接，15 个实取覆盖四种用途。固定已知来源回放命中 9/10。|四种用途标签只表示命中类型，实际特定协议的六问充分性需逐项审核。该问题集与 77 项 MetricResult、Gold-1–4 分母分别保留。 [66 题回执](../../master_redesign/knowledge/topic-coverage-final.json) · [覆盖和遗漏](../../../docs/master_knowledge.md)|
|2026-11-30 固定 Gold-2 共同条件对照|词项 Recall@6 52.456%（19 个有 Gold 的题），必需主张覆盖 37.745%（17 个有主张的题），预期可答最低合同 2/14，应拒答或跳过 7/7。比较的两侧 21 题逐项一致。|使用已暴露题，新增独立分母 0。 [共同条件回执](../../sleep_strength_20261130/knowledge/common-condition-comparison.json)|
|2026-12-01 首轮 Gold-2 修复对照|保留同一语料、许可、`all`、K=6、同评分器及零外部模型。Recall@6 从 52.4561% 到 87.5439%（19 题），必需主张覆盖从 37.7451% 到 83.8235%（17 题），预期可答完整合同从 2/14 到 10/14，应拒答 7/7。|已知工程误拒修复 8 题，剩余 4 题各有方法、适用性或许可缺口。新增独立专业答案分母 0。 [首轮修复同条件比较](../../repair_20261201/knowledge/fixed-condition-comparison.json) · [验收](../../../docs/repair_20261201_acceptance.md#知识覆盖与研究边界)|
|2026-12-01 固定 Gold-2 交付回归|固定 `all`、K=6、相同冻结语料和评分器、零外部模型。修前、修后均为 Recall@6 87.5439%（19 题）、必需主张覆盖 83.8235%（17 题）、预期可答完整合同 10/14、应拒答或跳过 7/7，原 21 题数值越权 0。|修复缺项描述与引用定位，21 题的状态、权限、排名和评分逐题一致。独立专业答案 Gold 分母 0。 [同条件回归回执](../../final_repair_20261201/knowledge/fixed-condition-comparison.json) · [验收与合法部分](../../../docs/final_repair_20261201_acceptance.md#固定21题与剩余材料)|

本轮重新对 Gold-1 至 Gold-4 文件计算 SHA-256，并逐个比对冻结回执，4/4 匹配。文件内题数依次为 18、21、8、1。Gold-1 是 Gold-2 的父版本，两者共有题纳入后续比较时保留原任务身份。

Recall@K 只计算有 Gold 的题中精确参考单元命中。Claim coverage 核对所需主张的被覆盖程度。最小合同还要求类型、领域、上下文和有效权限组。Answerability 和 Correct abstention 采用各题冻结预期。实际答案语义充分性另有逐点裁决。VO₂ 的历史漏锚点是 **retrieval failure**，空上下文和 RPE 换算是 **applicability failure**，商业 VO₂ 组件限制是 **permission failure**，STR-18 的协议误差依据属于**方法证据缺项**。对无法判断的空分母保留 null/不适用。

M01–M12 的新增资料用途和权利候选见 [主张候选矩阵](source_claim_candidate_matrix.csv)。本轮未写入 Source、Claim、应用规则、索引、审核、生产 release 或检索配置，也未调用外部检索与解释模型。独立专家核验、跨来源家族泛化、全部指标适用性、完整答案语义验收和个人科学校准仍各自需要证据。
