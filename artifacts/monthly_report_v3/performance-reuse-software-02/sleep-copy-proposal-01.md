# 睡眠 reference 完整复制方案 01

synthetic_only。此文件先于实现保存；判断仅来自旧 profile02/profile03 及源码，未跑新生成、模型、worker、profile、浏览器或微基准。基线 e9d7bbe。

采用 sleep_strength 私有容器图计划；不改 copying.py 公共 API，不用 pickle。每个 reference 第一次仍走 isolated_copy，第二次才认证并编译。仅 exact dict/list 和原 exact 原子类型准入；自定义容器、键或扩展值整图回原 isolated_copy，认证不调用 hooks。计划强持原型，仅存活于一次 build。

每次复制先用 dict.copy/list.copy 在 C 层复制全部容器，再按预存容器边修补为该行的新节点。全部 mutable 节点每行重建，图内共享及 cycle 保留，跨行和原型无 mutable 共享；原子对象 identity、字典顺序、NaN/Infinity/负零保留。准入保守限深 16、容器 4096、总条目 262144，越界走原算法；这些只决定实现路径，不改变分析规则。

不可变边界：_reference 在 build 内创建，原型在返回前不外泄，后续算法仅读取原型及其引用的 episode 字段，不写入它们。复制计划只可用在此边界，不能推广成对任意可变调用者对象的缓存。

旧 profile03 两次 build 共 5.638804305 prof 秒。1712 次 reference isolated_copy 共 2.224574983 prof 秒，84 次 _reference 共 0.200373218 秒。即使复制完全免费，收益也不超过 2.224574983 prof 秒；这不是实际墙钟节省，更不能承诺 15 秒目标。profile02 的同一复制边为 2.318241425 秒，不混用。

放弃 pickle：即便 exact 内部图经认证可以阻断自定义 reduce，仍增加反序列化边界，重建原子对象并改变 identity，而且无法免除原型不可变和认证证明。容器图计划更接近原复制合同。

暂不跨两个不同 scope 复用 raw/episodes/reference。两次 lower 不同，连通 episode、窗口筛选、source_conflicts、声明的有效性及审计和参考总体依赖窗口，直接取超集/子集会改事实。两个 build 的 _rows+observed_sleep_episodes+saved_main_sleep_episodes+_reference 全部成本仅 0.437369187 prof 秒，实际重复可消除部分更小，复杂度不值得。每个窗口的 rows、分母、fact_id 仍独立生成。

必要回归：对照原每行 isolated_copy 的完整 MetricResult/fact_id；别名、cycle、源/行隔离；所有原子 identity 与非有限值；自定义值/键/容器 hooks 次序；深/大图回退和原递归异常；一次使用不编译；多次仅编译一次；请求之间不共享计划。只跑目标测试、必要邻接和 Ruff；根代理统一后续实际测量。
