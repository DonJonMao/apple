# 检索1.5.1开发回放

2026-11-17。代码提交 [`49fc54a`](https://github.com/DonJonMao/apple/commit/49fc54adeba96982d3349b9c65e9f2cfed032999)。本次完整运行A–E及A_filtered，6组×21例，共126次查询。Gold已经公开并用于定位实现缺陷，因此全部结果都是开发回放，新增独立案例数为0。原始盲标AI结果及失败记录保留于 [原评测报告](v15_evaluation.md)，不回写为本次成绩。

## 冻结条件和改动

沿用Gold-2，SHA256 `4c2f93fa5b2648bd42c4a5fae25c516a8ee69273a9c449aaddbc671c84ec0311`；语料仍是冻结副本 `v15-benchmark-corpus-2`，没有因本地后续向量补建改变本次评测。模型、固定指标查询、来源审核绑定、K=6、RRF=60和融合候选20保持原配置。

改动为：完整单元的重叠精排窗口保留全部融合候选；在相同K预算内聚合已审核的完整主张；沿显式required_by关系核对必要依赖。所有六组均采用相同聚合规则，没有硬编码Gold的片段或答案。原始阶段名次和证据组选择分别审计。模型身份、领域配置、评分器和知识实现文件哈希保存在运行身份中，代码变化后不能混用输出续跑。

## 原15例子集的前后对照

此处保留原15例子集便于比较，但它们在本次全部属于已暴露开发案例。指标为逐案例宏平均；Recall、Precision、MRR、nDCG、主张覆盖及拒绝判定一致率的分母均为15。Precision以实际返回数为分母，最多6项。

|变体|Recall@6|Precision|MRR|nDCG@6|主张覆盖|拒绝一致率|
|---|---:|---:|---:|---:|---:|---:|
|A 词项|0.5644|0.2111|0.6667|0.5381|0.4944|0.3333|
|B 语义|0.4556|0.1778|0.5667|0.4808|0.3667|0.2667|
|C 融合|0.8867|0.3111|0.9000|0.8015|0.7889|0.5333|
|D 融合精排|0.8867|0.3111|0.8333|0.7636|0.7889|0.5333|
|E 生产过滤精排|0.8533|0.3000|0.8722|0.7855|0.7222|0.5333|
|A_filtered 生产过滤词项|0.5311|0.2000|0.6167|0.4891|0.4278|0.3333|

原E的Recall/主张覆盖为0.3533/0.1444，本次为0.8533/0.7222；相同过滤词项参考也从0.2344/0.1667提高到0.5311/0.4278。因此改善包含证据聚合本身的作用，不能全部归因于Embedding或精排。D与C的Recall及主张覆盖相同，D的MRR和nDCG更低，本次没有证明聊天精排相对融合额外改善。

## 全21例的领域对照

以下比较本次E与采用相同生产过滤及聚合规则的A_filtered。同一例可属于多个领域，不能把领域行相加作新分母。

|领域|案例数|Recall分母|E Recall|词项Recall|主张覆盖分母|E主张覆盖|词项主张覆盖|
|---|---:|---:|---:|---:|---:|---:|---:|
|physiology|5|5|0.7333|0.0000|5|0.6000|0.1000|
|strength|6|5|0.6000|0.5667|5|0.4333|0.3667|
|wearable|9|9|0.8296|0.4222|9|0.7222|0.3889|
|recovery|8|8|0.9333|0.8917|6|0.8611|0.7222|
|cardiometabolic|6|6|0.7778|0.0000|6|0.6667|0.0833|
|cross_domain|9|9|0.8296|0.4222|9|0.7222|0.3889|

本次E的全21例Recall宏平均为0.7965（19个有Gold片段案例），主张覆盖为0.6667（17个有必需主张案例）；A_filtered分别为0.5246和0.3922。已标注不适用/禁用证据准入率仍为0，预设显式冲突检出1/1；这些分母只覆盖有限AI标注，不代表未标注材料已经科学审定。

## 支持状态与保留失败

E有5例达到最小来源证据合同、15例证据不足、1例确定性跳过。Gold预期可答14例中5例达到合同，9例仍拒绝；7个预期拒绝/跳过全部保持正确状态。满足最小合同不表示全部Gold主张或完整自然语言答案都正确。全部126次结果的数值candidate权限均为false。

剩余失败包括：absolute-intake、bodyweight和历史能量案例缺定义绑定；设备总能量未召回完整定义与可识别性依据；同负荷次数及RIR仍缺定义/方法绑定；个人参考缺完整测量不确定性主张；sRPE-AU未聚合采集时点依据。具体缺少的片段、主张、证据组选择、适用条件和退化原因见 `failure-analysis.json`，不能用排名改善替代这些审核缺口。

D/E分别尝试50/49个精排窗口，5次查询发生严格排列无效或传输/JSON错误，均保留窗口审计并退回融合顺序：D的estimated-vs-observed、session-rpe-au、session-rpe，以及E的sleep-stage-estimate、army-estimate-formula-scope。所有成功窗口的候选覆盖核对通过，返回原文、来源和版本与真实原始片段逐字一致，没有截断或身份替换。冻结副本仍有21个被字节预算排除的结构单元，E的19个实际检索案例均明确降级。

运行采用四个隔离进程执行六组，已有查询向量为热缓存；耗时仅为并发单次观测，不作P95、统计显著性或加速结论。多窗口增加模型请求量，也没有在本次证明额外质量收益。

## 工件与复现

公开结果位于 `artifacts/v15/retrieval/development-run-4/`：`evaluation.json`、`filtered-lexical-and-latency.json`、`development-comparison.json`、`failure-analysis.json`、`execution.json`、`run-integrity.json`。原文、完整响应及向量留本地。曾中止的57次开发尝试另存中断回执，没有混入最终分母。

```bash
.venv/bin/python tools/v15_run_retrieval_benchmark.py \
  --root .local/v15/benchmark-snapshot-2 \
  --gold artifacts/v15/retrieval/benchmark-gold-2.json \
  --services-config .local/knowledge/model-services.json \
  --release-id v15-benchmark-corpus-2 \
  --private-output .local/v15/new-development-replay \
  --public-output artifacts/v15/retrieval/new-development-replay \
  --evaluation-purpose development_replay
```

顺序复现使用同一冻结输入，但聊天模型权重revision未核验，不能保证产生逐字相同的排列。当前五领域的已知题覆盖得到改善，完整v1.5验收仍须补齐剩余审核、心肺/周期调用链、超限单元及新的语言分层盲评，见 [完整目标清单](v15_goal_acceptance_audit.md)。

## 2026-11-30：睡眠与实际次数的本地增量

本次从实际 `4d2f5eae17b1eb5d9a5bab62ead699852907bf5f` 开始。原15题的 E 结果已从原逐题回执复算并保留于 [历史分母](../artifacts/sleep_strength_20261130/knowledge/historical-e-recomputed.json)：原 Recall@6 为 `5.3/15 = 35.33%`、主张覆盖为 `2.166667/15 = 14.44%`；已暴露开发回放为 `12.8/15 = 85.33%`、`10.833333/15 = 72.22%`。这里分子是各题比例之和，分母是题数，不是合并片段分母。原21题开发回放仅5/14预期可答题满足最小来源合同，仍有9题被拒答；7/7拒答或确定性跳过保持。没有用本次新题替换旧Gold，也没有把来源合同通过计作答案语义正确。

新的固定公共问题 `SLEEP-STRENGTH` 分开检查设备睡眠测量口径、急性研究暴露、力量结局及个人配对。复用 `question_sources` 的许可、版本、完整组、用途、适用性和冲突门禁；一次最多6段，加既有一次本地补检索最多6段，不调用远程模型。个人日期、时长、次数和场次身份仅在本地事实及收据中使用，公共问题不包含个人值。报告将这次检索纳入原 `questions`，因此当前来源状态、冻结引用和撤销检查均复用原链路。

真实公共库副本中，专属3项子主张从未覆盖变为全部可用，返回两项主张、7个唯一原文单元。实际定位、逐项输入输出、AI辅助审核、许可、前后检索及原W6语义核对见 [最终源收据](../artifacts/sleep_strength_20261130/knowledge/final/source-context.json)。28张受保护公共表的每个旧行均保留原字节，见 [逐表保护](../artifacts/sleep_strength_20261130/knowledge/final/preservation.json)。最初把新需求放进W6曾挤掉其HRV缺测解释；[该回归](../artifacts/sleep_strength_20261130/knowledge/review-r3/source-context.json)保留。最终使用独立的固定问题后，原W6的主张、限制、冲突和逐项回答状态前后精确相等，没有增加其预算。

Craven原版本为 `R4:fulltext:89f5d4c3f1608f83a09b:jats-owned-text-1.4.1`，许可CC-BY。读入的4个完整单元是段2、Table 1段22、力量结果段55与Table 5段56。研究暴露是急性24小时时段内的睡眠干预/对照，不是个人典型范围分类线；单次最大力量与多次力量耐力是不同结局。Table 5上肢18个结局的总体差为−1.63%，95%区间−3.30%至0.04%，不能套成某人的卧推次数变化；区间跨零也不证明每个人完全无影响。另复用 `FOLLOWUP-SLEEP-EPISODE-COMPARABILITY@followup-2026-11-27.1` 的3段原文及原审核，解释设备、睡眠时段和覆盖，不验证当前用户的测量误差。新主张只授权这些来源范围说明，不授权个人原因或数值处方。

这些原文定位和源解释仍待独立专业审阅；睡眠测量的目标设备/算法、个人重复测量误差、时间外人体效度、个人因果及训练决策效度均未验证。Gold-2是已暴露、有限资料池的AI标注，不是独立专业Gold。可答题“正确且实质作答率”、未标注语义完整性和真实人体效度的独立分母均为0，不能由51项软件检查或7段命中补足。软件专项及Ruff见 [测试](../artifacts/sleep_strength_20261130/knowledge/tests-final-r3.txt)和 [静态检查](../artifacts/sleep_strength_20261130/knowledge/ruff-final-r4.txt)。本次未重跑远程 E，不将新问题的资料命中称为旧15题的质量提高。

历史读取新增独立的当前权利投影：`knowledge/frozen_reading.py`只读当前原版本和组件许可，个人事实和原冻结对象不变。科学撤回用于当前状态注释，仍保留原历史；当前用途或显示许可不允许时，只在阅读投影隐藏相关原文单元。完整审计包含受限原文时停止本次下载，不将删减后的包冒充原冻结包；原包、正文和哈希保留。实际报告/完整审计往返、组件许可、商业范围、资料服务缺失和相同缓存再次读取的权限变更均有软件反例。S4收据按专属检索的实际状态区分未请求、不可用、失败和已执行，并记录实际初检/补检audit身份，不以其他问题已执行替代本题。

公共绑定安装器只读取已有合法原文，不下载或调用模型；先在独立公共库副本验证，再按本地安装范围应用。第二次执行的source/version/span/claim/edge及索引单元数量不增加，[幂等检查](../artifacts/sleep_strength_20261130/knowledge/idempotent/table-counts.json)保留明确读取产生的审计事件。默认公共库可能被既有运行服务读取，本轮没有写入该库，没有部署；真实独立应用的验收使用已安装的公共库副本。健康数据库不参与该命令：

```bash
.venv/bin/python -m tools.sleep_strength_knowledge \
  --root /path/to/public-library-copy --output /path/to/source-audit --apply
.venv/bin/python -m tools.sleep_strength_retrieval_replay \
  --root /path/to/frozen-corpus-copy \
  --gold artifacts/v15/retrieval/benchmark-gold-2.json --output /path/to/local-replay
```

第二条是同Gold-2、冻结发布 `v15-benchmark-corpus-2`、同K=6、词项、`candidate_scope=all`、相同零模型预算的本地开发回放。它与远程 E 分别报告；完整逐题分子、分母、零分母原因、过度拒答、限制和固定主张缺项在输出 `evaluation.json` 中，不改变旧评分口径。

本轮成对结果为21/21题的排名、状态、缺失主张、数值权限、限制及冲突逐项相等。[共同条件比较](../artifacts/sleep_strength_20261130/knowledge/common-condition-comparison.json)中 Recall@6为52.456%（19个有Gold片段题）、Precision为25.397%（21题宏平均）、原固定主张覆盖37.745%（17个有主张题）；两题零Gold与四题零主张分别保留零分母，不揉成0或1。可答最小合同仅2/14，过度拒答12题；正确拒答7/7，显式冲突1/1，越权数值授权0。问题级完整主张支持另列，未称作答案正确率。代码清单在成对回放结束后登记，未声称该清单是运行中源码稳定性监控；完整回归的冻结身份另见主交付回执。旧题链路这一轮没有改善，专属新问题的3项来源支持提升不计入其旧分母。
