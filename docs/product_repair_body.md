# 夜间身体条件与完整日分母修复

本专项从 `3d57a70` 的只读源码快照和实际 Repository 复现，使用同一批原始睡眠与采样修订生成修前、修后周月报。本页 `after-r4` 冻结是专项阶段的 `typed-body-facts-1.4`、`calendar-multi-period-1.1`、`joint-period-report-4.1.1` 样例，保留其原版本；最终 C 的 `4.2 / reading4` 正常页面由[最终浏览器回执](../artifacts/product_repair_20261130/report-product/browser-reading4-final/browser.json)复验相同身体事实。没有修改原压力夹具、私人健康库或原公共资料库，没有重启 8501。

可直接阅读[专项修后周报](../artifacts/product_repair_20261130/body-conditions/after-r4-week.md)、[专项修后月报](../artifacts/product_repair_20261130/body-conditions/after-r4-month.md)，与[修前周报](../artifacts/product_repair_20261130/body-conditions/before-week.md)、[修前月报](../artifacts/product_repair_20261130/body-conditions/before-month.md)对照。完整记录去向见[修前事实](../artifacts/product_repair_20261130/body-conditions/before.json)与[专项修后冻结回执](../artifacts/product_repair_20261130/body-conditions/after-r4.json)。

## 实际反例与修正

三周的有效日分别为 11 月 9、16、23 日。每周实际记录的睡眠区间为前一日 23:00 至当日 07:00；区间内外样本数量依次为 1:1、2:1、1:2。夹具仅写入真实睡眠/采样 source_revision，没有预先给采样填匹配标记。

| 同来源、设备、协议的指标 | 修前报告三周代表值 | 修后记录区间内 | 修后没有匹配到记录区间 |
| --- | --- | --- | --- |
| 呼吸率，次/分 | 16 → 12 → 20，本期 +8 | 12 → 12 → 12 | 20 → 20 → 20 |
| 血氧饱和度 | 94% → 98% → 90% | 98% → 98% → 98% | 90% → 90% → 90% |
| 腕温，°C | 36 → 35 → 37 | 35 → 35 → 35 | 37 → 37 → 37 |

修前正常详情已有两条条件序列，报告取出了睡眠事件却没有为测量绑定事件，因而误把条件混合。现在详情和报告共同调用 `bind_recorded_sleep_intervals`，按原有半开区间 `[start,end)` 绑定实际事件引用。准备过程复制测量行，不向冻结的原始修订添加派生标记。相同范围、来源筛选和 cutoff 下，详情、周报、月报的采样来源身份与每条事件引用一致。

例如 `health_sample:2` 实际采样于 `2026-11-09T01:00:00+08:00`，呼吸率原值 12，落在已记录的 23:00—07:00 区间内。修前报告把它和当日区间外的 20 合成 16；修后它进入 12 的序列，并保留实际 `observed-sleep` 引用。区间外样本只写“没有匹配到记录的睡眠区间”，不改称清醒。多个睡眠来源仍各自保留身份、冲突及原记录引用，不拼接成一晚。

边界检查覆盖开始端点纳入、结束端点排除、跨午夜、明确清醒片段的扣除、重叠睡眠来源冲突、来源筛选，以及晚到睡眠更正对旧 cutoff 的不可见性。真实睡眠修订使新可见报告改变归组；旧报告保留原来的事件和数值。

## 两个完整日与一个部分日

RHR 原始日值为 11 月 27 日 60、28 日 61、29 日 99 bpm，cutoff 为 29 日 23:00。完整日比较实际使用前两日，中位数为 60.5；29 日已有记录，但尚未成为完整日。周报、月报均写：

> 本期 2 个完整记录日用于比较，另有 1 个部分日已有记录；部分日原值保留，不进入完整日比较。

三条原值继续可查，点与表明确完整/部分日。范围显示实际结束时刻 `2026-11-29 23:00`，并标明结束不含，避免用只写日期的范围排除用户眼中的整天。

事实中的 `coverage` 明确完整记录日、部分记录日、全部已有记录日及对应日期；期间 summary 具有同名计数，点具有 `complete_day`、`day_status`。这些是日历完整性与实际记录覆盖，不证明整天连续佩戴。来源估计仍按真实发布点和支持窗口展示，不把日期数改成独立测量次数。

## 页面、冻结与原记录

[最终 C 正常身体入口真实浏览器回执](../artifacts/product_repair_20261130/body-conditions/detail-browser-reading4-final/receipt.json)从 `final-095e23e` 冻结快照启动真实应用，前后核对官方 586 份源码及身体模块实际导入路径。`/night` 路由的两条实际 Plotly 数据分别为四个 12 和四个 20；真实点击 SVG 点后，由服务端绘图索引解析到同一 Repository 采样 `health_sample:2` 及睡眠事件，缩放和滚动后已打开记录仍在。[390 像素原记录截图](../artifacts/product_repair_20261130/body-conditions/detail-browser-reading4-final/selected-sleep-interval-record-390.png)展示实际时间、数值与条件。图控件与主题选择使用不同状态身份，避免真实点选重跑时写入 Plotly 只读状态。中间 [r7 回执](../artifacts/product_repair_20261130/body-conditions/detail-browser-r7/receipt.json)保留原源码身份，不充当最终 C 的 UI 源码核验。

同一轮又从正常 `/sleep` 入口选择“睡眠事件、时长与分期”，实际图点为三次 8 小时。真实点击首点打开 `health_sample:1`，对应 Repository 中没有采样 `id` 的睡眠 episode；缩放和滚动后仍保留所选记录。[睡眠点选截图](../artifacts/product_repair_20261130/body-conditions/detail-browser-reading4-final/selected-sleep-episode-record-390.png)与回执记录原生选择事件、原始引用及 episode 身份，页面没有异常。测试知识库由公共备份以只读连接另做独立 SQLite backup。

报告的图点、正文、重新打开和下载使用同一冻结事实；正常报告浏览器与下载由本轮报告产品验收统一记录。这里另从实际导出的审计文件离线重建完整周报、月报，逐字段相等；完整审计包含公共资料原文，仅保存在隔离 cache，不发布。[四份新旧冻结核对](../artifacts/product_repair_20261130/body-conditions/old-and-new-body-freezes-exact.json)证明加入后续实际睡眠修订后，两份 `3d57a70` 报告与两份新报告的身体事实和 Markdown 仍精确不变。

另以冻结 `90de32e` 的实际模块路径[复现睡眠点选的 `KeyError: 'id'`](../artifacts/product_repair_20261130/body-conditions/selected-sleep-before-90de32e-proof.json)：真实睡眠 episode 具有 `episode_id / source_record_ids`，不保证有采样 `id`。最终 C 点选使用原始记录引用，并保留 episode 引用；[实际 Repository 回归 17 项通过](../artifacts/product_repair_20261130/body-conditions/selected-sleep-regression-r1.txt)，没有改动身体事实或统计。早期历史驱动试验的导入及断言错误回执一并保留，不作为修前通过证据。

公开资料来自[本轮只读源 SQLite 备份](../artifacts/product_repair_20261130/body-conditions/public-knowledge-backup.json)：158 个 source、20 个 theory；2,614 / 428 是修订时钟。[验证后 authority 核对](../artifacts/product_repair_20261130/body-conditions/public-knowledge-authority-after-validation.json)精确不变。没有配置远程健康模型。

## 剖析后的等价优化

基线 100k 月报 cProfile 中 `body_facts` 累计约 11.848 秒，逐期 `_daily_summary` 和重复解析边界是可见成本；该插桩计时只是诊断。修正条件逻辑后先保存[优化前源码身份](../artifacts/product_repair_20261130/body-conditions/optimization-before/source.json)，再将同一流的点按实际分配时刻一次放入日历桶，并在 `_points`、`_daily_summary` 局部预解析固定边界。原日代表值、完整/部分日分母、等长窗口、原始点、睡眠引用、低频估计及重叠/重复支持语义不变；此纯优化不另改版本。

[五次交错成对阶段计时](../artifacts/product_repair_20261130/body-conditions/body-stage-paired.json)使用原 100,001 条健康记录、10,000 训练组夹具的 SQLite 只读备份，按原 cutoff 选择 33,513 条身体记录。每次完整输出逐字段精确相等且 SHA 相同，原输入所有字段和原夹具文件 SHA 均不变。中位数 **4.354 → 2.461 秒**。这是身体阶段的 5 次本地计时，不是整份冷生成成绩、P95 或浏览器提速比例。

另有四组精确等价检查覆盖周/月夜间与部分日、DST、午夜分配、低频估计重复发布及重叠支持。只保存[一份完整阶段输出的无损 gzip](../artifacts/product_repair_20261130/body-conditions/body-stage-single-full-output.json.gz)，原始 SHA 与解压字节数在回执中，5 次原始时间全部保留；没有反复写出巨量完整阅读对象。

修前 [8 项反例失败](../artifacts/product_repair_20261130/body-conditions/tests-before.txt)；修正及优化后[相关专项 125 项通过](../artifacts/product_repair_20261130/body-conditions/targeted-optimized-r1.txt)，含当时新增 16 项及已有身体、日历、科学事实与页面回归；随后睡眠点选加入第 17 项，结果见上文。[Ruff 通过](../artifacts/product_repair_20261130/body-conditions/ruff-final.txt)。这些专项与本轮全量回归有重叠，不累加。浏览器早期缺少本机可执行文件/动态库、隐藏诊断标记等待错误及真实状态键冲突的回执保留；r7 为中间成功轮，最终 C 由 `detail-browser-reading4-final` 独立收口。实体手机、人体效度、整体性能与部署各以总交付的实际结果为准。
