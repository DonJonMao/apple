# Process feasibility 01：剩余瓶颈与下一步优化只读审阅

## 结论与证据范围

当前产品 e450528 的 serial worker04 为 **25.291022 秒**。相同产品源码、相同 UTC／月／完整数据的 runtime-hook 实验为 **19.042153 秒**，完整 multi 与 08 无任何忽略字段的差异，Markdown 519752 B 逐字节相同。实验包含额外收尾，属于实验路径，不是已集成产品或正式浏览器 P95。两次冷调用不是多样本配对统计，不能把差值当普遍性能保证。

最值得继续看的是 **保存阶段的图检查与 JSON 编码**，以及 **IPC 后重复的 Python 图检查**。现有证据不支持把剩余约 5.5 秒叫作“大图返回拷贝”，也不支持直接以 native JSON 成功替代原 numeric／exact-container 检查。单纯在现有 `_buffer_plan` 加一个 id memo，大概率触达不到真正重复的大 sleep reference，不能据此承诺收益。

本轮没有修改产品、重跑报告／性能／模型。只读取已完成 receipt、已有 cProfile、源码和已冻结数据库的只读对象尺寸；另保存了一个已执行的 17 例纯合成 codec 语义探测。**没有启动 native 单图微基准**，避免与 root 的正式 browser09 测量重叠。

主要证据：

- `process-feasibility-01/receipt.json`、`private-ipc/child-receipt.json`。
- `candidate-worker-04/receipt.json`。
- `candidate-profile-04/profile.json`、`generation.prof`，以及较早 profile03；这些 profile 的源码早于当前私有 sleep freeze，仪器秒不能直接套到当前真实耗时。
- 当前产品源码 SHA `53201e05f3e8edb6b9014b327c375e37f4e1bb0e81bb5594d0e809af4da205de`；snapshot `81b4c6736b3b6c6c1a30f094e1adb1280a893906f27df802bcd46c3c045ad2e7`。

## 1. 从实际事件能确定什么

| 区间 | 实际秒 | 解释／限制 |
| --- | ---: | --- |
| 启动 child 的 Popen 调用 | 0.000508 | 不是 child 的全部 import／初始化时间 |
| parent facts 前段 | 约 4.16 | 原 progress 到 multi 调用附近 |
| parent 真正 period_questions | 5.716301 | 4.216353 → 9.932654；原后续 question 通知已不能表示这段工作 |
| join 开始 → payload 读取及 SHA 完成 | 1.387436 | 包含 child 剩余计算／退出等待、receipt／amendment 检查、17.30 MB 读取及 hash；不能全部称为 IPC |
| payload 已读取 → 反序列化及父图检查完成 | 1.382955 | pickle load 与遍历 146255 个唯一容器未分别计时，不能把全部归给任一函数 |
| child 合并完成附近 → 保存通知 | 约 0.796 | 后续 sleep question／计划／描述事实／Markdown 等正常生产流程 |
| 保存通知 → 最终实验返回 | **5.542898** | 13.499255 → 19.042153，含发布／保存／commit／普通读取及实验退出收尾 |

serial04 的保存通知 → 返回是 **5.774094 秒**。实验同段略小，不能解释为已验证的保存算法改进：二者没有改保存算法，且对象别名、缓存与主机运行状态存在差异。

child 的传输 payload 只有 **17,296,206 B**，不是此前按 JSON 存储估算的约 75 MB。pickle 保留别名／重复字符串，不能拿 JSON 展开尺寸假设传输成本。child 函数计时为 11.009654 秒，但明确排除了进入该函数前的解释器／driver imports；函数内部仍含产品 imports、guards、计算、图检查和序列化，尚无子阶段划分。

从外包络可算：`11.320095 - 0.052488 - 11.009654 = 0.257952 秒`。这是 child 函数之外的启动／前置 driver 工作、退出和 parent 读取校验等的合计空间，并不是全部产品 import 成本的上限。重做持久进程池不能据此宣称会省 1～2 秒；产品 imports 在 11.009654 内仍未分离。

### 距离 15 秒的算术约束

- 还差 **4.042153 秒**。
- 即使把整个 join／读取／反序列化／验证区间 2.770391 秒全部删除，也只有 **16.271761 秒**。这是不可直接实现的算术下界，说明 IPC 单项不足以达标。
- 即使删除 payload 读取后全部 1.382955 秒，也仍为 **17.659198 秒**；真实可省只是其中重复检查的一部分，unpickle 仍必需。
- 若其他区间完全不变，仅保存段要从 5.542898 降到约 **1.500745 秒**才到 15 秒，约需削减 73%。现有 evidence 没有证明 native inspection 或 id memo 单项能做到。

## 2. 剩余保存段不是“大图返回 copy”

`create_report` 的 cold cache 保存的是 `verified = (payload_json, Markdown, signature, with_judgment)`，不是整个 multi 图。最终默认 `load_report(include_details=False)` 读取 reading object，不重建完整 multi。

已有 profile04 的调用关系证据：

| 旧 profile04 项目 | 仪器秒 | 能说明什么 |
| --- | ---: | --- |
| `publish` | 9.640837 | 主要范围在持久化 |
| `save_content` | 8.800902 | 保存段大头 |
| `JsonInspection` | 4.060268 | 当时 scan_members 3.475103、scan_fast 0.564743 |
| `_save_multi_period` | 3.178584 | 其中 encoded_members 1.624222、后续 make_manifest 1.544168 |
| `persist(current)` | 0.316364 | 当前 analysis 的 JSON／保存有成本，但不是数秒大头 |
| `load_report` | **0.017465** | 最终普通读取很小 |
| `cached` 直接调用的 `isolated_copy` | **0.107216** | 不支持把全局 isolated_copy 归给返回阶段 |
| 全局 isolated_copy | 2.233441 | 其中 session_as_of 1.737907、sleep copies 0.234460；这些位于计算阶段，后续产品已优化 |

profile04 源码 SHA 为 `2c84afd6…`，当前为 `53201e05…`。当前 private owner 明显减少了重复容器；实验 IPC 图只含 146255 个唯一容器。**不能声称当前 inspection 就耗实际 4 秒，不能按 profile 比例机械换算当前秒数。** 这张表仅定位需要审查的函数，不是新产品的分项测量。

只读当前已冻结对象体积：multi parts 70 行、65,840,657 B；series-details 18,626,681 B；calendar-day 8,864,471 B；reading 1,731,002 B；muscle-judgment 描述事实 3,214,300 B。普通返回只读 reading，原图仍在冻结对象内。降低 reading 数据量、推迟 catalog／证据保存或不等待 commit 不能作为保持当前完整交付边界的优化。

## 3. 最小风险的实验候选：避免重复传输图验证

当前 child 在序列化前已完整执行 exact builtin／string-key／无环检查，期间 detached owner 活跃；parent 又在受限 unpickler 之后重复同一图检查。私有路径还有固定 child／nonce、私有 0700 IPC 目录、payload 长度与 SHA、禁止 globals/persistent references 的 unpickler、source／driver／amendment／authority guards。

可评估把 parent 的第二次完整 `json_fact_graph` 改为验证 **child 的认证结果与这个确切 payload SHA 的绑定**，保留 child 完整检查、受限加载及全部 authority／source／账本检查。只适用于本进程自己启动、自己验证的私有 child 输出，绝不能扩大为接受外部 pickle。

这不会改科学值、存储 FORMAT 或公共 API，实验改动范围比产品并行集成小。可用空间严格小于 1.382955 秒，因为该区间还包括必需的 unpickle。**目前没有分项时间，未验证任何净收益。** 未来如获授权，先分别标记 unpickle、parent graph walk，再比较同输入；不要直接把整个 1.38 秒算为可省。

此候选不能单独达到 15 秒，也不是删除权限或数据完整性 guard。

## 4. Native JsonInspection 目前不能直接实施

已保存精确小型语义探测到 `native-json-inspection-feasibility-01/type-probe-01.py`、`type-probe-01-stdout.jsonl` 和 `type-probe-01-receipt.json`。它是先前工具 stdin 实际执行的 17 例源码／stdout 归档，归档时没有重跑。配置为 **orjson 3.13.0**，三个 `OPT_PASSTHROUGH_DATACLASS | OPT_PASSTHROUGH_DATETIME | OPT_PASSTHROUGH_SUBCLASS`，没有 default。

| 已实测输入 | native 行为 |
| --- | --- |
| builtin tuple | 接受为 JSON array |
| str/int/float/dict/list/tuple subclass；str subclass key | 全部拒绝 TypeError |
| dataclass、datetime | 拒绝 TypeError |
| Enum(TEXT)、IntEnum(SMALL) | 仍接受 |
| UUID、orjson.Fragment | 仍接受 |
| float NaN | 接受并输出 **null** |
| 2**100、IntEnum 的 2**100 | 拒绝 TypeError |

因此 native 成功不能证明“只有 exact builtins”，也不能证明 finite。用现有必须执行的 stdlib member 编码加 `allow_nan=False`，可以对这些 member 发现非有限数，但还需要解决：

1. 原 storage 允许 NaN/Infinity：严格编码失败必须走原路径，不能把原本可保存的值变成新异常、null 或部分缓存。
2. 只严格编码 multi members 会漏掉 payload 的 current／questions／calendar 等处的 NaN。后者如果错误标记 fast-compatible，即使 reader 有 stdlib fallback，原 eligibility／decoder 合约仍变了。
3. Enum/IntEnum/UUID/Fragment 的 native 接受与原 ordinary_json 检查不同；部分会在 stdlib 编码阶段再失败，原异常和扩展 hook／遍历顺序尚未验证。不能把“多数普通数据成功”当作普适 fallback 已保真。
4. native 会生成并丢弃一个完整 JSON 展开 buffer，仍有 CPU／峰值内存成本；其 GIL 在调用期间持有，不能把它放 ThreadPool 就声称 CPU 并行。
5. Infinity、精确 int64/uint64 endpoints、cycles、扩展 hook 顺序和 nonfinite-outside-multi 尚未做当前探测，receipt 已明确列出。

作为可选、失败回原逻辑的验证器，集成面确实小于整套产品进程池；但当前边界证据不足，**不建议直接上实现，更没有实测收益数字**。公共 fast_json_compatible 及 decoder 语义应保持。单图微基准未启动；待正式测量空窗再评估也不会改变这些语义要求。

## 5. private owner 重复 reference 与 FORMAT1 memo

private owner 使同一 detached reference 在多个 sleep row 内共享。JSON 仍逐边展开同一个对象，因而减少 Python 容器复制不等于减少 JSON 编码／存储量。

### 只在当前 `_buffer_plan` 加 id memo 不够

- `encoded_members` 仍先把 25 个完整顶层成员各编码一次；memo 从后续 plan 才启用，省不了这一步。
- 两个 sleep 成员分别约 24,881,638／16,728,181 B，总计 **41,609,819 B**。它们初始完整编码后，后续 plan 又编码其 item／frontier。
- `_plan_sequence` 对一个约 5.1 MB、能落一行的 group 直接 `_canonical(item)`。真正共享的 reference 藏在 group 的 rows 内，plan 不下探这些位置，因此仅缓存 `_buffer_plan` 接触到的节点通常看不见重复引用。
- profile04 的 `_buffer_plan` 只有 91 调用；这与图里几十万容器的规模不同。不能把一个小 memo 宣称为全图去重，也不能重新引入此前昂贵的全树 features 表。

### 更可审阅的方向：先规划，再生成最终字节

首先可以研究以临时 buffer／plan 的**实际字节数**证明 monolithic 超限，避免先完整编码超限 sleep 父节点再编码子项；既有 FORMAT1、canonical stdlib bytes 和 reader 都可保持。两个父成员合计约 41.6 MB 是明确的重复展开工作量参考，**不是已测节省秒数**。当前全 multi 约 65.8 MB，加这两个再次展开约为 107 MB 量级；不应把字节减少比例等同于时延减少比例。

必须保留小报告 legacy 原字节、fit 成员的单 part、真实 row budget、没有临时孤儿对象、旧 reader/audit、NaN／大整数／mixed-key／custom／cycle 的原行为。尤其不能因为取消首次完整编码而失去原来的 cycle 拒绝；临时规划在 monolithic 最终选择前也不能提前写入不需要的持久子对象。

更进一步，FORMAT1 现有 fields/list/item/reference 节点本身可以表达共享子值，理论上不必新 FORMAT。只对 private owner 明确登记、只读且强引用持有的 detached reference 做 encoded buffer／plan memo，比任意图的全局 id cache 更可控。但要让 codec 在 fit group 内识别这些子值，需要 producer 路径／受控 frontier，或增加遍历；现有代码不是加一行 memo 即可。保持完整 fit group 一 part 时仍需展开字节，仅减少编码计算；若持久化更深 structural references，则改变布局与读放大，需双向 reader／audit 和条目完整性回归。

不建议直接升级新格式、引入通用 graph serializer、用 orjson 输出替代 canonical part bytes，或无生命周期保护地缓存 id。离线 audit 会以 stdlib canonical 重编码对象核验 digest，native 输出即使值相同也可能改变浮点／空白字节并破坏这个约束。

## 6. 建议顺序与不能承诺的内容

1. 先发布本轮 **25.291 产品／19.042 实验、均完整等价但仍未达 15 秒** 的事实，保留正式 browser09 结果及所有失败。
2. 下一个最小实验候选是分离并评估重复 parent 图验证，完整保留 child 的认证及其 payload SHA 绑定；没有数字前不写“能省 1 秒”。
3. 保存侧优先评估“避免首次超限父编码／复用实际 buffers”的 FORMAT1 内部方案，胜过未经证明的 native 类型捷径或新存储 FORMAT；同样先做小型 codec／字节工作量验证，再做真实整段测量。
4. native 类型边界未闭合前不进入产品实现。若以后微基准有价值，也必须覆盖完整 payload 的非有限数和扩展语义，不能只测正常 multi。
5. 不优先做返回 copy、持久进程池、ThreadPool CPU 并行、把原样编码移到已处于关键路径的 child、推迟完整持久化。把某项工作从 parent 移到 child 可能只延长当前 11 秒 child，而没有净收益。

目前没有一个已验证的低风险单项优化能保证再省 4.042 秒。上述是明确可检验的候选与工作量边界，不是性能验收或新增实施／模型授权。
