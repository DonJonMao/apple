# Freeze 内部睡眠 reference 共享读审 02

synthetic_only。仅阅读当前 11da352 源码与既有 profile04 调用边，未改 src/tests/tools，未运行产品、profile、模型、微基准或测试。

**否决直接共享现 _reference 原型；可考虑每个原型先完整隔离一次，再仅在 create_report 私有冻结装配内共享该快照。** 原型的 daily_points.protocol/source_ids/source_revisions 直接引用 episodes；prepare_report_judgments._sleep_index 又把对应字段借给 case.points.sleep。任意可注入的 request.client.judge 能改这些容器，直接共享会污染 reference。一次完整 isolated_copy 得到的私有快照可切断这条路径。

## 必须保留的所有权边界

公共 build_sleep_strength/build_multi_period、直接 _assemble 默认调用仍保留现隔离。用单独内部 freeze 入口与拥有者能力，禁止公共布尔 flag 或环境 ContextVar 让重入公共调用暗中共享。作用域必须覆盖 _assemble 返回到 publish/save_content，最终 create_report 仍只返回 load_report 解析的冻对象。每个窗口/build 各自有快照，不跨 scope、缓存或请求共享。扩展图继续逐行走原 isolated_copy 与 hooks 次序。

还要覆盖 training_associations._sleep_pairs 把 row.reference 借给 longitudinal associations.exposure.reference 的路径。标准代码仅向 pair 外层写比较结果，没有改 reference；prepare_report_judgments 不从 associations 取 reference，也不把 row.reference 放进 cases。append_sleep_strength_question、sleep_strength_receipt、attach_report_plan、renderer、save_content、compact/finding projections 对快照只读。标准 transport 接收新建 JSON 字符串；可注入 client 接收 case，但在快照先隔离的前提下无该快照路径。

## 旧 profile04 可证成本边界

| 边 | prof 秒 | 含义 |
|---|---:|---|
| 1712 次 _ReferenceCopies.copy | 1.136446431 | 包含下面首次隔离、认证和材料化 |
| 84 次首次 isolated_copy | 0.234460113 | 一次隔离仍必须保留 |
| 84 次认证/计划 | 0.251005175 | 不能自动视为可省 |
| 1628 次 plan.copy | 0.647301282 | 分配 151404 list + 99308 dict |
| _scan_members | 3.475102810 | 包含所有 multi，非全部是重复 reference |
| seen.clear | 0.020380542 | 只可能有部分减少 |
| _scan_fast | 0.564742644 | 已跳过 seen 的 multi，不计 reference 收益 |

保留首次隔离后，copy 的宽松理想上限小于 0.901986318 prof 秒；若保留当前认证，可归因的材料化上限仅 0.647301282 秒。共享快照让 seen 检查少扫重复图，但目前无按 reference 拆分的扫描归因；用全部 _scan_members 加 clear 作故意宽松的扫描上限 3.495483352 秒。合并宽松上限 4.397469670 prof 秒；保留现认证时为 4.142784634 秒。它们都包含必要工作、忽略新开销，实际收益更小。不得把 save_content 8.8009 或 inspection 4.0603 再相加，也不能将 prof 秒换算为实际 worker 秒。

## 局部 JSON 编码缓存

物理共享本身不会减少 stdlib 对重复边的 JSON 编码。当前 56 次 sleep canonical_hash 实际是 54 组 + 2 个完整 sleep metric，共 1.895569448 prof 秒；whole multi 一次 hash 1.623651524 秒；全部存储 _canonical 2.631851585 秒（所有成员，包括 top-level 真实编码和分块）。三个不重叠边之和 6.151072557 prof 秒只是 touched-work 上限，睡眠重复片段只占其中一部分，不能加到全局 canonical_hash 4.8631 上。

缓存子图 hash 无法复用父 SHA256；需要把完整子图 JSON 原字节仍然插入每条边。hash 模式是 sort_keys=True / ensure_ascii=False / default=str / allow_nan=False / 默认空格；storage compact 是无空格 / allow_nan=True / 无 default；小 legacy monolithic 又要原空格。至少按模式隔离，绝不能共用错误字节。

**编码缓存暂缓。** stdlib dumps 没有“返回原始子树 JSON”的回调；default 返回字符串、JSON 字符串子类或不加 token 边界的文本替换都会改数据。若进一步试验，只能是私有 exact/string-key/finite/acyclic 图的片段或骨架计划，每个标量仍按同模式 stdlib 输出，并证明 token-aware 组合、转义、排序、循环/扩展/错误顺序。Python 逐项编码可能反而比现 C 编码更慢，当前没有净收益证据。缓存仅此 report、强引用、按模式、有限内存，并在所有退出路径释放，不引入通用缓存或 pickle。

必要回归包括：公开默认与重入调用隔离；注入 client 修改 case 中 sleep 协议/ID/revisions 不污染冻 reference；计划/受控transport/撤销与异常；include_details/frozen-read 后逐行 mutation 隔离；完整 multi/MD/hash/存储字节及旧格式一致；扩展、深图与循环 hooks/异常顺序。编码方案另须精确字节对照及恶意占位符/Unicode/数值边界证明。
