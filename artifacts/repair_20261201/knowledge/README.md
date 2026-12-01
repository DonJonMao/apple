# R1 与 R6 工程证据

## 实现与实际入口

R1 在原 `answer_targets` 保持覆盖语义；`support.target_relations` 按完全相同的命题与范围、当前适用条件区分支持、反驳、限定及部分关系。收据、普通周/月正文和依据展开显示被回答的命题、方向、双方引用及用途限制。完整限定不会被部分反驳改写为完整反驳。全部合法适用审核组的已知相反方向不会被 K 或前20候选截掉；预算内用完整组同时保留双方，超预算仅冻结引用元数据和分歧，原文不超预算。没有因引用存在而授予个人病因或训练处方。

许可原因只通过该确切目标的当前已审核绑定追溯；同时核对 claim、edge、binding 的适用条件、原文本身份及冻结 edge 成员。其他候选的版权排除不污染缺失目标。源服务失败、未配置、未找到当前用途、适用性不符和当前用途许可不符保留实际原因。个人配对与确定性数值独立保留。

R6 沿既有检索链在同一合法候选范围内召回明确的已审核 metric 绑定；在固定 K 内先选择完整必要组，再保留能放入剩余位置的该指标其他已审核部分，最后填充背景。没有 Gold/case/claim ID 特判，没有新资料、放宽许可或扩充检索 K。个人重复测量误差、睡眠事件区间并集的方法证据类型来自同一 `domains.method_evidence_types` 科学输入合同；正常绑定、公开审核包安装器、分配目标和最终门禁复用这一处定义。新审核可进入新发布，旧发布成员不静默增加。部分来源通过既有 `product.explain_metric` 与普通解释页可读，完整 `source_explanation` 权限仍为False；不把部分当完整。

## 验收表行

|条目|用户操作／数据|预期结果|旧版实际结果|修复位置|新版证据|结论|
|---|---|---|---|---|---|---|
|R1|真实合成绑定检索；仅反驳、正反同命题、限定/部分、耐力范围错配、确切/无关许可；周/月冻结后点观察展开依据|方向、命题、适用范围与引用一致；分歧和实际缺项保留；个人数字与原权限独立|旧逻辑4 failed / 14 passed，明确把反驳与限定记支持、未识别无显式边的相反关系、全局版权污染|knowledge/support.py、topics.py、sleep_strength.py、metric_retrieval.py，原period_report与review_page消费层|`r1-before.txt`；`direction-budget-matrix.txt`：31 passed；真实绑定→检索→正常create_report周/月→load_report→AppTest点观察并核对正文方向、依据标题/页码、精确span身份|通过；合法材料范围与独立专业审核另列|
|R6|原21题，同Gold/冻结语料/索引、all、K6、原评分器、零模型|12个旧缺项逐题有去向；可修误拒全部修复；7/7拒答、已有2题和零权限保持|最低合同2/14，完整合同2/14；拒答7/7|原metric_retrieval分配/绑定召回；单一方法契约；既有product与解释页部分说明；原回放工具|`fixed-condition-comparison.json`、`21-case-table.md`、`twelve-case-audit.json`；最终最低与完整合同均10/14，7/7拒答，错误放行与越权均0|8道工程误拒修复；其余4道精确记录未覆盖用途/许可和可答部分，不改期待标签|

## 12题去向与仍缺的内容

完整逐题材料见 [twelve-case-audit.json](twelve-case-audit.json)。每题包含原期待、全部必需子主张、确切版本/原文定位、审核边、许可/适用性、初始检索是否命中、在哪一层失去完整支持、最终用户普通解释与未满足部分。固定目录是23个版本、68,728个span、72个claim、80个edge，见 [frozen-corpus-census.json](frozen-corpus-census.json)。另核查潜在原文目录与词项位置，见 [unreviewed-candidate-census.json](unreviewed-candidate-census.json)。后者仅是待审阅读位置，绝不授予来源用途或增加回放成功数。

四道尚未满足完整来源合同：

|案例|已核对且仍缺的具体内容|当前用户读到什么|后续所需|
|---|---|---|---|
|bodyweight-dynamic|冻结 BODY-MASS-TREND 只有动态能量与基线可识别性，缺本体重测量的 measurement_definition 审核绑定|动态能量/可识别性的一般限制与原引用，明确完整证据仍不足|从已持有合法资料中选定适用测量定义与方法并追加明确用途审核；新发布单列评估|
|repetitions-comparison|S6现审核组覆盖群体次数差异和外推限制，未覆盖同负荷实际次数比较的 measurement_definition|已审核群体差异和方法限制；不授予个人校正/换算|记录次数与同动作、器械、负荷、原组位、实际RIR的确切方法用途审核；新发布单列|
|rir-boundary|原case为adult_athletes，现有冻结RIR边明确healthy_adults；无当前适用的STR-10定义/方法绑定，空计算也不能伪造direct RIR身份|缺记录/确定性结果；相关读物不冒充适用支持|适用于原运动员范围的来源/用途审核；需要direct RIR的绑定仍须真实已计算记录身份，新发布单列|
|commercial-excludes-nc-original|E1精确版本为usage_scope_not_cleared；E7为noncommercial_scope_required；只剩E8合法测量定义|E8准则测量解释作为可答部分，受限原文不呈现，完整合同继续未达|精确版本/组件的商业使用许可，或合法替代材料与相同用途审核；新语料版本重评|

这里的“缺”限定为该冻结发布缺适用审核或许可；不声称所有未审核原文都没有相关材料，也没有把一次Top-K失败当“全库无材料”。未新增公共资料或授权到固定分母。独立专业答案Gold与独立人体效度分母均为0；AI辅助来源审核不是独立专业认证。

## 可重跑命令与原结果

无需私人健康数据库的核心反例：

```bash
.venv/bin/python -m pytest tests/knowledge/test_sleep_strength_receipt.py tests/knowledge/test_partial_method_answer.py tests/knowledge/test_v15_ranked_coverage.py tests/knowledge/test_v15_metric_candidate_scope.py tests/knowledge/test_v15_binding_packet.py -q
```

整仓及真实浏览器须使用交付总表的隔离源码、合成健康库和合法公共资料副本。知识专项全量从隔离cwd运行是376 passed / 84.39s（另新增2个预算组合随后通过；最终整仓统一收集并验证）。原topic回归不改断言保持通过；两处旧“all范围应拒绝已有完整合法绑定”断言改为正向核对原文字节、完整组、原K和权限，前后失败均保留。

固定回放（只写自己的公共副本）：

```bash
.venv/bin/python -m tools.sleep_strength_retrieval_replay --root /path/to/frozen-public-corpus-copy --gold artifacts/v15/retrieval/benchmark-gold-2.json --output /path/to/new-replay
```

真正成对最终输出是 [replay-baseline-final/evaluation.json](replay-baseline-final/evaluation.json) 与 [replay-audited-final/evaluation.json](replay-audited-final/evaluation.json)。各侧源码哈希前后严格相等，语料/索引/Gold/许可候选/K/模型预算相等，评分器哈希相等；真实candidate逐题False。不稳定或未补齐子主张的中间回放均保留，但不作为最终结论。

已安装的合法公共副本从正常周/月生成得到4份完整来源上下文报告，签发正文与重开及完整审计往返一致，见 `installed-product-reports/receipt.json`。未安装新用途的默认公共副本从正常create_report→load_report明确保留 no_applicable_claim；11/17 10次等个人数值仍在，见 `default-product-receipt.json`。原文只在本地知识副本与私有核查文件，未发布进这些公开工件。
