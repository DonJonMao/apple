# F2／B4 收尾修复证据

基线：`d935f1d8b591a3efcb0322f797d731373bc74128`。执行从独立工作区启动，只用合成健康库、合法公共库副本和零外部模型预算。没有读取用户PDF或私人健康数据库；源码与测试最终由总验收统一冻结。

|条目|旧实际与区分反例|实现与当前结果|实际入口与证据|
|---|---|---|---|
|F2 同来源逐命题方向|同claim支持A、反驳B、限定C合成一行；A分歧会给同claim其他目标加冲突。另复现两edge分别引第1/2页却各句列两页|收据逐target/关系/完整性/前提组织句子，绑定保留自身edge/span引用；人群、暴露、结局有值才显示，原来源说明只列一次。A新增反方只影响A，B与C保持各自方向与条件|真实普通周/月后台生成→正文→展开依据→实际下载，四份报告和旧下载原字节见 [sentence-browser-preflight2/receipt.json](sentence-browser-preflight2/receipt.json)。新增两edge/两位置的独立定位测试通过|
|B4 缺项补充方向|缺研究适用方法、测量定义审核或许可时，泛称证据不足，RIR空记录模板会提示先补连续记录。追加反例证明已合法覆盖的定义，其冗余受限/人群不符来源也误污染真实方法缺项|检索返回结构化evidence_gaps，只以当前指标、冻结允许edge及仍未覆盖type归因。product与普通解释页按类型映射；定义/人群/许可与个人记录缺项分开。合法部分保留，数值候选权限保持False|五个旧可见失败及两个冗余edge失败保留；实际原Gold四题由explain_metric进入真实普通页逐句核对，见 [four-gap-user-guidance.json](four-gap-user-guidance.json)|

## 逐句及定位合同

新收据版本为3。`statements` 每项只表示一个确切目标、一个方向和一份完整性/条件判断；带该目标的 `target_claim`、`relation`、`answer_complete`、`target_coverage_complete`、`required_context`、`conflicted`、单项 `target_judgments`、当前绑定的引用与定位。`source_contexts` 按来源claim/version保留来源说明一次。旧冻结阅读与下载不重写。

`metric_retrieval._metric_claims` 把实际审核edge的span身份带到该binding；topics的相反方向引用和receipt每句话只使用该binding的定位。完整证据组、K、来源权限和科学授权规则没有改变。与该目标相关的已校验派生适用条件同时冻结，不能在检索后被丢掉而使C的前提变未知。

F2反例及正向覆盖：同一出处支持A／反驳B／条件X限定C；反方只反驳A；交换输入顺序；X未满足；同target部分与完整证据并存；后续撤销或许可改变，新状态与旧签发字节分开；同一claim两edge分别引第1／2页，句子及展开严格对应各自页。`f2-before.txt`、`f2-two-locator-before.txt`保留真实失败，`final-contracts-locations.txt`为17项合同专项通过。

## 原四题用户实际读到什么

以下消息来自结构化缺项及普通页面实际caption的精确相等断言，不是按case ID或提问词编写回复。完整basis保留实际evidence_type、审核edge/claim、适用条件与当前用途原因；个人记录若不足单列。

|原固定题|普通页核心句子|合法部分|
|---|---|---|
|bodyweight-dynamic|尚缺这项指标具体测量定义的适用审核依据；应补相应定义与测量方法审核，增加训练记录不能补足这类依据。|已保留2项来源部分|
|repetitions-comparison|尚缺这项指标具体测量定义的适用审核依据；应补相应定义与测量方法审核，增加训练记录不能补足这类依据。|已保留1项来源部分|
|rir-boundary|当前人群缺少适用的已审核方法依据；应补相应方法与适用范围审核，增加训练记录不能改变研究适用范围。|不把不适用的相关读物写成有效方法依据|
|commercial-excludes-nc-original|当前用途受来源使用许可限制；应核对此用途的许可或选择获准来源，增加训练记录不能解除许可限制。|已保留1项来源部分|

只有个人记录不足、来源要求已经满足时，仍能提示“个人记录不足；可补充这项指标所需的实际记录后再比较”。数值已知时保留该数值。`PROMPT_VERSION=5`和检索输出版本1.6.2使新请求不会复用缺少新结构的旧解释任务；历史冻结不改写。

## 固定21题与复测

正式回放是 `replay-before/evaluation.json` 与 `replay-final/evaluation.json`，二者固定Gold-2、原冻结语料与索引、许可候选范围all、K=6、原评分器及零模型预算；每侧源码运行前后相等。控制原有set同分组的排列顺序，双方均以 `PYTHONHASHSEED=0` 启动，不把随机tie-order当质量改善；先行未固定seed的试跑已留本地，仅用于定位这一评测条件，见 `replay-execution.json`。

最终比较与全部分母见 `fixed-condition-comparison.json`。正式两侧逐题合同、状态、权限、排名与软件评分全部一致：10/14最低及完整来源合同、7/7应拒答或跳过、candidate数值授权0，21题保持、0题退化。Recall@6=0.875438596491228（分母19），Precision@6=0.373015873015873（分母21），必需子主张覆盖=0.8382352941176471（分母17）。本轮未将既有10/14冒充从2/14新增的提升；这个指标不是自然语言答案准确率，独立专业答案Gold分母仍为0。

最短核心复测（从不含私人`.local`的独立测试工作区运行）：

```bash
PYTHONPATH=src:. /path/to/.venv/bin/python -m pytest tests/knowledge/test_final_sentence_bindings.py tests/knowledge/test_missing_evidence_guidance.py -q
PYTHONHASHSEED=0 PYTHONPATH=src:. /path/to/.venv/bin/python -m tools.sleep_strength_retrieval_replay --root /path/to/frozen-public-corpus-copy --gold artifacts/v15/retrieval/benchmark-gold-2.json --output /path/to/new-replay
```

真实F2浏览器工具是 `tools/final_sentence_browser.py`；默认路径全部落独立合成运行目录，真实后台生成、检索、冻结、页面与下载均用应用原入口。软件fixture允许synthetic审核环境，不表示真实文献获独立专业认可。

## 公开与本地材料

本目录公开部分仅包含合成F2出处/训练数据、代码及测试回执、原固定题的指标与声明权限、文献定位/身份和已有审核的说明。真实公共来源原文、完整知识库与数据库均留在本地，不发布受限原文；四题普通来源说明是已有reviewed paraphrase，不复制原文段落。未收集或使用用户PDF与模型凭据。公开文本与原冻结公共语料的完整span及连续160字符片段比对、禁入文件检查见 `public-material-check.json`；该回执只给身份和计数，不包含原文。公开文本与原冻结公共语料的完整span及连续160字符片段比对、禁入文件检查见 `public-material-check.json`；该回执只给身份和计数，不包含原文。

`textbook-inventory.json`为只读公共库元数据清单：Lanphere《The Physiology of Exercise》第3版（281页、CC BY-NC4.0，当前作背景候选）；MacIntosh《Open Textbook of Exercise Physiology》v1.0（778页、CC BY-NC4.0，部分章节明确未写；实际有VO₂定义/协议范围审核用途）；《Anatomy & Physiology 2e》实际为OSU/Biga等2025改编版（2070页、CC BY-SA4.0，作背景候选）。全文件页存在不等于主题、版式、第三方图表与逐章科学用途均已完整核验；资料不授权个人处方。
