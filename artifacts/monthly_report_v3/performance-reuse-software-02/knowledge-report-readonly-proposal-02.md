# 同报告知识读取：只读方案 02

结论：存在重复原行读取，但不建议现在实现跨阶段原行缓存。现有证据没有证明明显更大的安全净收益；先等待 worker03 判断实际剩余差距。

本方案只阅读现有源码及 candidate-profile-03 的 pstats，没有打开数据库、运行产品、模型、测试或新 profile。profile03 的源码为 e9d7bbe／82965eec…；47.068 秒包含仪器开销，完整 multi 与 Markdown 等价、知识权威前后未变。它不是当前 worker 延迟或 p95。

## 能量化的范围

- question_sources：5 次／5.092 秒；eligible_candidates：9 次／3.622 秒。
- core._claim：1899 次／2.082 秒，其中 _spans：1809 次／1.858 秒；这些成本互相包含。
- Libraries.span：12087 次／1.013 秒；source：5857 次／0.599 秒，两者整函数成本合计 **1.613 秒**，这已经包含所有首次读取和必要返回构造，不能当成可删时间。
- 不涉及 eligible 权限 SQL 的候选原行 SQL 叶节点合计 **1.021611 秒**；同口径七组纯 JSON loads 叶节点合计 **0.762957 秒**；合计 **1.784568 秒**。这里没有重复加上祖先时间，但也没有证明每次都是重复命中，未扣除缓存探针、复制和首读成本，不是收益预测。未归入这些叶节点的游标迭代／材料化成本不在该加总中。
- Libraries.eligible：6976 次／0.722 秒，原调用和全部检查保留，不计入候选收益。
- prefiltered_version_groups 虽有9次调用，昂贵 aggregate SQL 实际只有1次、0.847秒。其后已经命中当前 workbench 的 authority 缓存，不能把1.016秒总成本当作9次扫描可消除。

详尽的原始调用计数、caller SQL/JSON叶节点和时间存在同名 JSON；以上均是旧仪器包络，不可换算成实际净收益或15秒承诺。

## 确实重复的原行

1. `_claim_links` 每次执行有序 source_claim 扫描，随后 `_claim` 又按主键读取该行；前提、完整组、最终 currentness 阶段还会再次取相同键。可复用本次已经请求过的完整 SQL 原行，不能复用“审核通过”。status、answer revision、完整 spans、上下文、依赖、冲突和环境检查照常执行。
2. `Libraries.span` 是 span、version、source 的连接投影。可按本报告、include_metadata、已校验 source authority epoch 和 span ID 保存完整原行；rights、identity、source state／epoch、scope override 都不能只按 ID 假定不变。`source()` 还要保留唯一 alias 解析语义。只按需保留访问过的 ID，不预加载全库。
3. version 书目信息已有单次 scan 缓存；有367次实际读取。evidence-edge 的原行可以按完整查询参数和排序复用，但解析出的前提集合、replaced 集合、完整组、上下文或选择不能复用。其直接 SQL 成本很小，不值得据此引入批量 join 系统。

## 必须守住的边界

现有 `knowledge-authority-revision-1` 覆盖两库来源／别名／版本／span／审核／clearance／notice／supersession／index、claim／rule／lifecycle／domain／evidence edges等权威表。retrieval audit、acquisition log 和 query-vector cache fill 不增加 authority；document index 更新会增加。

`knowledge_authority_clock` 通过新只读连接取得 committed 状态，不能验证当前原连接未提交的数据。任一 sources/theories 连接处于事务时应清空并绕过 memo，包括读事务、未提交撤回、回滚及事务结束后的转换。缓存必须绑定原 Libraries 实例、路径与 inode、database_id、schema／trigger指纹和两库 authority；关闭、替换、不可读或追踪缺失均不能继续使用。

每次命中若都 fresh 查询 revision／PRAGMA，将替代原本一次 PK／join 的一部分工作，SQL 次数未必下降。`data_version`、`total_changes` 可探测变更，但 audit也会变化，不能把它们当权威版本。每次完整 clock 会新开两库、检查 schema／trigger；现有14次成本约0.0476秒，绝不能扩大到一万多次命中。

只在 question／scan 边界读取 epoch 则须前后夹检，变化后丢弃并重新读取该阶段；否则扫描期间的旧 status／rights 会陈旧。重新执行整次检索还会影响现有有界补查次数和 audit，不能悄悄引入。

`_still_current` 及嵌套 span／claim 读取、topics 末尾以“当前撤回优先”为目的的 `_claim`、保存前 authority复核应继续走 live bypass。rights、撤销、前提、冲突、完整性、来源用途和环境门禁保留原判断，不能缓存 eligible 或 _claim 的成功／失败。

原 SQL tuple／JSON字符串可留在私有 map；公开 dict/list 仍必须隔离。source manifest、claim payload 和 evidence links 若缓存已解码值，则每次返回须复制；复制成本可能抵消小 JSON 解码收益。负结果、异常和部分失败不应进入后续结果。

## 决定

暂不实现跨阶段原行缓存。较保守的完整原 JSON 字符串解码 memo 不改 SQL／权限语义，但仍受约0.763秒全部解析包络限制，且需付返回复制成本。更广的 source/span 原行缓存有真实重复机会，却缺乏唯一访问分母与净收益证据；实时失效和最终 live bypass会增加复杂度。

等 worker03 完成后再决定是否值得做窄原行试验。本方案没有提交实现、没有新增模型授权、没有生成／模型／基准调用，也不宣称能达到15秒。
