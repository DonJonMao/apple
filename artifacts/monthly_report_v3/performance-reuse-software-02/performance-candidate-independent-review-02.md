# 性能候选02独立只读代码审核

**声明范围内未发现阻断缺陷。没有实际性能判定。** 审核者为 `/root/probe01_review`，属于独立助手代码审核，不是真人或专业审核。本次只读源码、测试源码和既有软件回执；没有执行产品、模型/HTTP、测试、基准、profile、worker 或浏览器，没有编辑源码、tests、tools 或任何 probe/facts07 原件及其审核目录。

基线为 `e9d7bbe6ac781f163ff5e55692e902f263e9f7a5`，当前 HEAD 为 `fdef020171babb42b241d22644859fc22dfedc69`，候选全源码 SHA 为 `2c84afd6bc05378385055fa0ed7b403220ac244a95d1c963777a31ea35723db2`。被审 sleep_strength SHA 为 `c86fe4b7…`，storage SHA 为 `16a9e229…`；完整源码、测试及证据 SHA 见同名 JSON。

`ReferenceCopies` 首次保留原 `isolated_copy`，重复使用才认证一次私有原型。精确内建原子类型保留对象身份、非有限数值和字典顺序；全部 dict/list 节点浅复制后逐条修补可变边，可保留行内 aliases/cycles，同时隔离不同行。认证不调用自定义容器/键/值/元类 hooks；扩展类型及深大图从原根退回旧复制，保留原 hook 顺序、memo 关系及异常。原型和节点强引用限制在单次 build，现调用链返回前不修改原型；此前 episode 复用未改变。

storage 删除 size hint 后，数值兼容、decoder 标志和 mixed-key/custom-container 回退仍保留。512 步形状判断只路由，fit/overflow 都由实际编码 bytes 判断。可 fit 的成员直接存一行；mapping 按实际 key/value UTF-8 长度和标点计算，证明溢出才写 pending children。若子图已经写入，子图自身必超预算，其父也不能 fit；因此可 fit 的父图不会遗留临时子行。数组逐项编码、按实际字节贪心分块，超大项保留旧 `item` wrapper，不会被 `list` 展开破坏嵌套或顺序。

循环图在完整 member 编码阶段仍由 stdlib 拒绝。递归下行到子图，字符串二分、索引按 children 二分；不可缩的索引预算不足仍明确抛错，没有发现相同分片无限递归。叶和索引都核对实际行预算，SQLite 的 limit−1024 余量不变。正常小报告最终仍用原带空白 `json.dumps` 字节，compact fit 不替代 legacy fit。FORMAT1 语法和旧 reader/audit/tamper/lazy-read链未改变；分片布局及 identity 可以变化，不能声称新旧 manifest/part 原字节相同。

发布仍在现有 `BEGIN IMMEDIATE` 中，任何异常回滚 report/analysis/content；`_save_multi_period` 的 finally 释放成员 buffer。低层保存仍由调用者拥有事务边界，失败途中可能已有未提交 part 尝试，由发布事务回滚；未增加局部提交。

只读核验的现有证据：copy 回执绑定当前源码/测试，记录目标15项及同生产源码邻接51项通过；buffer XML为70项通过、0失败。equivalence05 的 storage/脚本 SHA 与当前一致，记录80情境×3预算的240比较、151种布局改变、80次默认预算 legacy 比较，旧新 reader、审计重建及行限制一致。70项XML本身未携带源码SHA；未把回执核验说成审核者重跑测试。

这两项改动没有新的实际时延、峰值内存或端到端样本；未知窄子树仍可能重复编码，成员缓存也单独占用内存。不能由此次代码审核或软件比较判定性能目标达成。
